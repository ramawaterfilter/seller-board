-- WP-31 slice 31a (replica M8a): tax masters and B2B documents (spec §3.7, §7.4; cookbook §12G).
-- The app RECORDS B2B documents and computes GST for reporting. It never generates IRN /
-- e-invoices or e-way bills and never files GST returns. Rates, thresholds and settings are
-- data (⚠ UNVERIFIED until CA sign-off), never constants in code. Adapted to this repo:
-- product_master -> cost.product_variant, ws.warehouse -> inv.warehouse, supplier state and
-- GSTIN live in tax.entity_setting, every table carries workspace_id for RLS. Receipts,
-- export realisation, commission and price lists are slice 31b. Additive only.
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE SCHEMA IF NOT EXISTS tax;
CREATE SCHEMA IF NOT EXISTS b2b;
GRANT USAGE ON SCHEMA tax, b2b TO app_rw;

-- ---------------------------------------------------------------- tax
CREATE TABLE IF NOT EXISTS tax.gst_state (          -- public reference data (GST state codes)
  code CHAR(2) PRIMARY KEY CHECK (code ~ '^[0-9]{2}$'),
  name TEXT NOT NULL,
  is_union_territory BOOLEAN NOT NULL DEFAULT false
);
INSERT INTO tax.gst_state(code, name, is_union_territory) VALUES
  ('01','Jammu and Kashmir',true),('02','Himachal Pradesh',false),('03','Punjab',false),
  ('04','Chandigarh',true),('05','Uttarakhand',false),('06','Haryana',false),('07','Delhi',true),
  ('08','Rajasthan',false),('09','Uttar Pradesh',false),('10','Bihar',false),('11','Sikkim',false),
  ('12','Arunachal Pradesh',false),('13','Nagaland',false),('14','Manipur',false),('15','Mizoram',false),
  ('16','Tripura',false),('17','Meghalaya',false),('18','Assam',false),('19','West Bengal',false),
  ('20','Jharkhand',false),('21','Odisha',false),('22','Chhattisgarh',false),('23','Madhya Pradesh',false),
  ('24','Gujarat',false),('26','Dadra and Nagar Haveli and Daman and Diu',true),('27','Maharashtra',false),
  ('29','Karnataka',false),('30','Goa',false),('31','Lakshadweep',true),('32','Kerala',false),
  ('33','Tamil Nadu',false),('34','Puducherry',true),('35','Andaman and Nicobar Islands',true),
  ('36','Telangana',false),('37','Andhra Pradesh',false),('38','Ladakh',true),('97','Other Territory',true)
ON CONFLICT (code) DO NOTHING;

-- Indian financial year label: 2026-04-01 .. 2027-03-31 -> '2026-27'
CREATE OR REPLACE FUNCTION tax.india_fy(d DATE) RETURNS TEXT LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN EXTRACT(MONTH FROM d) >= 4
    THEN EXTRACT(YEAR FROM d)::int || '-' || lpad(((EXTRACT(YEAR FROM d)::int + 1) % 100)::text, 2, '0')
    ELSE (EXTRACT(YEAR FROM d)::int - 1) || '-' || lpad((EXTRACT(YEAR FROM d)::int % 100)::text, 2, '0') END $$;

CREATE TABLE IF NOT EXISTS tax.hsn_rate (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  hsn_code TEXT NOT NULL CHECK (hsn_code ~ '^[0-9]{4}([0-9]{2}){0,2}$'),
  description TEXT,
  gst_rate NUMERIC(9,6) NOT NULL CHECK (gst_rate >= 0 AND gst_rate <= 1),
  effective_from DATE NOT NULL, effective_to DATE,
  source_note TEXT NOT NULL CHECK (length(source_note) BETWEEN 1 AND 300),
  maker_id UUID NOT NULL REFERENCES ws."user"(id), checker_id UUID REFERENCES ws."user"(id),
  approved_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  CHECK (effective_to IS NULL OR effective_to >= effective_from),
  CHECK (checker_id IS NULL OR checker_id <> maker_id),
  CONSTRAINT ex_hsn_rate_overlap EXCLUDE USING gist (workspace_id WITH =, hsn_code WITH =,
    daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&)
);

CREATE TABLE IF NOT EXISTS tax.entity_setting (     -- per selling entity; values ⚠ CA to confirm
  legal_entity_id UUID PRIMARY KEY REFERENCES ws.legal_entity(id),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  state_code CHAR(2) REFERENCES tax.gst_state(code),           -- supplier state (NULL = not set)
  gstin TEXT CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'),
  aato_cr NUMERIC(12,2) CHECK (aato_cr IS NULL OR aato_cr >= 0),  -- NULL = unknown -> flags UNKNOWN
  udyam_registered BOOLEAN,                                     -- NULL = unknown (CD-23)
  irn_required_aato_cr NUMERIC(12,2) NOT NULL DEFAULT 5,
  irn_late_aato_cr NUMERIC(12,2) NOT NULL DEFAULT 10,
  irn_report_days INT NOT NULL DEFAULT 30,
  ewb_threshold NUMERIC(18,4) NOT NULL DEFAULT 50000, ewb_currency CHAR(3) NOT NULL DEFAULT 'INR',
  updated_by UUID, updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CHECK (gstin IS NULL OR state_code IS NULL OR substr(gstin,1,2) = state_code)
);

CREATE TABLE IF NOT EXISTS tax.lut (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  fy TEXT NOT NULL CHECK (fy ~ '^[0-9]{4}-[0-9]{2}$'),
  lut_ref TEXT NOT NULL CHECK (length(lut_ref) BETWEEN 1 AND 60),
  valid_from DATE NOT NULL, valid_to DATE NOT NULL CHECK (valid_to >= valid_from),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (legal_entity_id, fy)
);

-- ---------------------------------------------------------------- b2b masters
CREATE TABLE IF NOT EXISTS b2b.territory (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  code TEXT NOT NULL CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{0,19}$'),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, legal_entity_id, code)
);
CREATE TABLE IF NOT EXISTS b2b.salesperson (        -- DPDP: minimal fields only
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  code TEXT NOT NULL CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{0,19}$'),
  display_name TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 80),
  territory_id UUID REFERENCES b2b.territory(id),
  active BOOLEAN NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, legal_entity_id, code)
);
CREATE TABLE IF NOT EXISTS b2b.customer (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  customer_code TEXT NOT NULL CHECK (customer_code ~ '^[A-Z0-9][A-Z0-9-]{0,19}$'),
  legal_name TEXT NOT NULL CHECK (length(legal_name) BETWEEN 1 AND 160),
  trade_name TEXT,
  customer_type TEXT NOT NULL CHECK (customer_type IN ('distributor','dealer','institution','intercompany')),
  counterparty_legal_entity_id UUID REFERENCES ws.legal_entity(id),
  gst_registration_type TEXT NOT NULL DEFAULT 'regular'
    CHECK (gst_registration_type IN ('regular','composition','unregistered','sez','overseas')),
  gstin TEXT CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'),
  pan TEXT CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
  state_code CHAR(2) REFERENCES tax.gst_state(code),
  country CHAR(2) NOT NULL DEFAULT 'IN',
  place_of_supply_default CHAR(2) REFERENCES tax.gst_state(code),
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  credit_terms_days INT NOT NULL DEFAULT 30 CHECK (credit_terms_days BETWEEN 0 AND 365),
  credit_limit NUMERIC(18,4) CHECK (credit_limit IS NULL OR credit_limit >= 0),
  credit_limit_currency CHAR(3),
  salesperson_id UUID REFERENCES b2b.salesperson(id),
  territory_id UUID REFERENCES b2b.territory(id),
  msme_registered BOOLEAN NOT NULL DEFAULT false,
  tds_194q_deductor BOOLEAN NOT NULL DEFAULT false,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','on_hold','archived')),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (workspace_id, legal_entity_id, customer_code),
  CHECK ((customer_type = 'intercompany') = (counterparty_legal_entity_id IS NOT NULL)),
  CHECK (gst_registration_type NOT IN ('regular','composition','sez') OR gstin IS NOT NULL),
  CHECK (gstin IS NULL OR state_code IS NULL OR substr(gstin,1,2) = state_code),
  CHECK ((credit_limit IS NULL) = (credit_limit_currency IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_b2b_customer_gstin ON b2b.customer (workspace_id, legal_entity_id, gstin)
  WHERE gstin IS NOT NULL AND status <> 'archived';

-- DC-10 numbering: external (default) = doc_no entered at posting; internal = gap-free at posting.
CREATE TABLE IF NOT EXISTS b2b.doc_series (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  fy TEXT NOT NULL CHECK (fy ~ '^[0-9]{4}-[0-9]{2}$'),
  doc_type TEXT NOT NULL CHECK (doc_type IN ('invoice','export_invoice','credit_note')),
  prefix TEXT NOT NULL DEFAULT '' CHECK (prefix ~ '^[A-Za-z0-9/-]*$'),
  pad_width SMALLINT NOT NULL DEFAULT 5 CHECK (pad_width BETWEEN 1 AND 10),
  next_no BIGINT NOT NULL DEFAULT 1 CHECK (next_no >= 1),
  numbering_mode TEXT NOT NULL DEFAULT 'external' CHECK (numbering_mode IN ('external','internal')),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE (legal_entity_id, fy, doc_type),
  CHECK (char_length(prefix) + pad_width <= 16)
);
CREATE TABLE IF NOT EXISTS b2b.doc_number_registry (   -- one registry across invoices and credit notes
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL, fy TEXT NOT NULL, doc_no TEXT NOT NULL,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('invoice','export_invoice','credit_note')),
  doc_id UUID NOT NULL, registered_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (legal_entity_id, fy, doc_no)
);

CREATE TABLE IF NOT EXISTS b2b.import_batch (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  kind TEXT NOT NULL CHECK (kind IN ('invoices')),
  file_name TEXT NOT NULL, file_sha256 TEXT NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
  mode TEXT NOT NULL CHECK (mode IN ('validate_only','commit')),
  status TEXT NOT NULL CHECK (status IN ('validated','rejected','committed')),
  row_count INT NOT NULL DEFAULT 0, error_count INT NOT NULL DEFAULT 0, duplicate_count INT NOT NULL DEFAULT 0,
  documents INT NOT NULL DEFAULT 0,
  errors JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_by UUID NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, kind, file_sha256, mode)
);

-- ---------------------------------------------------------------- b2b documents
CREATE TABLE IF NOT EXISTS b2b.invoice (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),            -- the entity's B2B channel account
  customer_id UUID NOT NULL REFERENCES b2b.customer(id),
  doc_type TEXT NOT NULL DEFAULT 'invoice' CHECK (doc_type IN ('invoice','export_invoice')),
  doc_no TEXT CHECK (doc_no IS NULL OR (char_length(doc_no) BETWEEN 1 AND 16 AND doc_no ~ '^[A-Za-z0-9/-]+$')),
  numbering_mode TEXT CHECK (numbering_mode IN ('external','internal')),
  doc_date DATE NOT NULL,
  fy TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','posted','cancelled')),
  supply_type TEXT NOT NULL CHECK (supply_type IN ('intra_state','inter_state','export_lut','export_igst','sez_lut','sez_igst')),
  supplier_state_code CHAR(2) NOT NULL REFERENCES tax.gst_state(code),
  place_of_supply CHAR(2) REFERENCES tax.gst_state(code),
  export_lut BOOLEAN NOT NULL DEFAULT false, lut_id UUID REFERENCES tax.lut(id),
  customer_snapshot JSONB,
  currency CHAR(3) NOT NULL,
  fx_rate NUMERIC(20,10) NOT NULL DEFAULT 1 CHECK (fx_rate > 0),
  salesperson_id UUID REFERENCES b2b.salesperson(id), territory_id UUID REFERENCES b2b.territory(id),
  credit_terms_days INT NOT NULL CHECK (credit_terms_days >= 0), due_date DATE NOT NULL,
  invoice_discount NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (invoice_discount >= 0),
  freight_charged NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (freight_charged >= 0),
  freight_borne NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (freight_borne >= 0),
  freight_taxable NUMERIC(18,4) NOT NULL DEFAULT 0, freight_gst_rate NUMERIC(9,6) NOT NULL DEFAULT 0,
  freight_cgst NUMERIC(18,4) NOT NULL DEFAULT 0, freight_sgst NUMERIC(18,4) NOT NULL DEFAULT 0,
  freight_igst NUMERIC(18,4) NOT NULL DEFAULT 0,
  taxable_total NUMERIC(18,4) NOT NULL DEFAULT 0, cgst_total NUMERIC(18,4) NOT NULL DEFAULT 0,
  sgst_total NUMERIC(18,4) NOT NULL DEFAULT 0, igst_total NUMERIC(18,4) NOT NULL DEFAULT 0,
  grand_total NUMERIC(18,4) NOT NULL DEFAULT 0,
  is_intercompany BOOLEAN NOT NULL DEFAULT false, counterparty_legal_entity_id UUID REFERENCES ws.legal_entity(id),
  external_ref_type TEXT CHECK (external_ref_type IN ('customer_po','shopify_draft_order','amazon_business_order','legacy_invoice','other')),
  external_ref TEXT CHECK (external_ref IS NULL OR external_ref ~ '^[A-Z0-9/_.-]{1,60}$'),
  dedup_status TEXT NOT NULL DEFAULT 'unchecked' CHECK (dedup_status IN ('unchecked','clear','warning','acknowledged','blocked','overridden')),
  dedup_override_reason TEXT, dedup_override_by UUID REFERENCES ws."user"(id),
  source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','import')),
  import_batch_id UUID REFERENCES b2b.import_batch(id),
  maker_id UUID REFERENCES ws."user"(id), checker_id UUID REFERENCES ws."user"(id),
  approved_at timestamptz, posted_at timestamptz, posted_by UUID REFERENCES ws."user"(id),
  cancelled_at timestamptz, cancelled_by UUID, cancel_reason TEXT, cancel_credit_note_id UUID,
  irn TEXT CHECK (irn IS NULL OR irn ~ '^[0-9a-fA-F]{64}$'), irn_ack_date DATE,
  ewb_no TEXT CHECK (ewb_no IS NULL OR ewb_no ~ '^[0-9]{12}$'), ewb_date DATE,
  notes TEXT,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (status = 'draft' OR maker_id IS NOT NULL),
  CHECK (checker_id IS NULL OR checker_id <> maker_id),
  CHECK (status NOT IN ('approved','posted') OR checker_id IS NOT NULL),
  CHECK (status <> 'posted' OR (doc_no IS NOT NULL AND posted_at IS NOT NULL)),
  CHECK (status <> 'cancelled' OR cancelled_at IS NOT NULL),
  CHECK (export_lut = (supply_type IN ('export_lut','sez_lut'))),
  CHECK (NOT export_lut OR lut_id IS NOT NULL OR status = 'draft'),
  CHECK (supply_type NOT IN ('export_lut','export_igst') OR (place_of_supply IS NULL AND doc_type = 'export_invoice')),
  CHECK (doc_type = 'export_invoice' OR currency = 'INR'),
  CHECK (is_intercompany = (counterparty_legal_entity_id IS NOT NULL)),
  CHECK ((external_ref IS NULL) = (external_ref_type IS NULL)),
  CHECK (deleted_at IS NULL OR status = 'draft'),
  CHECK (cgst_total = sgst_total AND freight_cgst = freight_sgst)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_b2b_invoice_docno ON b2b.invoice (legal_entity_id, fy, doc_no) WHERE doc_no IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_b2b_invoice_extref ON b2b.invoice (legal_entity_id, external_ref_type, external_ref)
  WHERE external_ref IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_b2b_invoice_period ON b2b.invoice (workspace_id, legal_entity_id, doc_date);

CREATE TABLE IF NOT EXISTS b2b.invoice_line (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  invoice_id UUID NOT NULL REFERENCES b2b.invoice(id),
  line_no INT NOT NULL CHECK (line_no > 0),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  description TEXT,
  hsn TEXT NOT NULL CHECK (hsn ~ '^[0-9]{4}([0-9]{2}){0,2}$'),
  uom TEXT NOT NULL DEFAULT 'NOS',
  qty NUMERIC(14,4) NOT NULL CHECK (qty > 0),
  list_price NUMERIC(18,4) NOT NULL CHECK (list_price >= 0),
  disc_pct NUMERIC(9,6) NOT NULL DEFAULT 0 CHECK (disc_pct >= 0 AND disc_pct <= 1),
  invoice_discount_alloc NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (invoice_discount_alloc >= 0),
  taxable NUMERIC(18,4) NOT NULL CHECK (taxable >= 0),
  hsn_rate_id UUID REFERENCES tax.hsn_rate(id),
  gst_rate NUMERIC(9,6) NOT NULL CHECK (gst_rate >= 0 AND gst_rate <= 1),
  cgst NUMERIC(18,4) NOT NULL DEFAULT 0, sgst NUMERIC(18,4) NOT NULL DEFAULT 0, igst NUMERIC(18,4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL,
  warehouse_id UUID NOT NULL REFERENCES inv.warehouse(id),
  foc BOOLEAN NOT NULL DEFAULT false,
  UNIQUE (invoice_id, line_no),
  CHECK (cgst = sgst),
  CHECK ((cgst = 0 AND sgst = 0) OR igst = 0),
  CHECK (NOT foc OR taxable = 0)
);

CREATE TABLE IF NOT EXISTS b2b.credit_note (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  store_id UUID NOT NULL REFERENCES ws.store(id), customer_id UUID NOT NULL REFERENCES b2b.customer(id),
  linked_invoice_id UUID NOT NULL REFERENCES b2b.invoice(id),
  doc_no TEXT CHECK (doc_no IS NULL OR (char_length(doc_no) BETWEEN 1 AND 16 AND doc_no ~ '^[A-Za-z0-9/-]+$')),
  numbering_mode TEXT CHECK (numbering_mode IN ('external','internal')),
  doc_date DATE NOT NULL, fy TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','posted','cancelled')),
  reason TEXT NOT NULL CHECK (reason IN ('sales_return','price_adjustment','post_sale_discount','scheme_rebate','deficiency','invoice_cancellation','other')),
  reason_note TEXT,
  gst_adjusted BOOLEAN NOT NULL DEFAULT true,
  currency CHAR(3) NOT NULL,
  taxable_total NUMERIC(18,4) NOT NULL DEFAULT 0, cgst_total NUMERIC(18,4) NOT NULL DEFAULT 0,
  sgst_total NUMERIC(18,4) NOT NULL DEFAULT 0, igst_total NUMERIC(18,4) NOT NULL DEFAULT 0,
  grand_total NUMERIC(18,4) NOT NULL DEFAULT 0,
  gst_deadline DATE,
  maker_id UUID REFERENCES ws."user"(id), checker_id UUID REFERENCES ws."user"(id),
  approved_at timestamptz, posted_at timestamptz, posted_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (status = 'draft' OR maker_id IS NOT NULL),
  CHECK (checker_id IS NULL OR checker_id <> maker_id),
  CHECK (status NOT IN ('approved','posted') OR checker_id IS NOT NULL),
  CHECK (status <> 'posted' OR (doc_no IS NOT NULL AND posted_at IS NOT NULL)),
  CHECK (gst_adjusted OR (cgst_total = 0 AND sgst_total = 0 AND igst_total = 0)),
  CHECK (deleted_at IS NULL OR status = 'draft'),
  CHECK (cgst_total = sgst_total)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_b2b_cn_docno ON b2b.credit_note (legal_entity_id, fy, doc_no) WHERE doc_no IS NOT NULL;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_invoice_cancel_cn') THEN
    ALTER TABLE b2b.invoice ADD CONSTRAINT fk_invoice_cancel_cn
      FOREIGN KEY (cancel_credit_note_id) REFERENCES b2b.credit_note(id);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS b2b.credit_note_line (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  credit_note_id UUID NOT NULL REFERENCES b2b.credit_note(id),
  line_no INT NOT NULL CHECK (line_no > 0),
  linked_invoice_line_id UUID NOT NULL REFERENCES b2b.invoice_line(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  hsn TEXT NOT NULL, qty NUMERIC(14,4) NOT NULL DEFAULT 0 CHECK (qty >= 0),
  taxable NUMERIC(18,4) NOT NULL CHECK (taxable >= 0),
  gst_rate NUMERIC(9,6) NOT NULL,
  cgst NUMERIC(18,4) NOT NULL DEFAULT 0, sgst NUMERIC(18,4) NOT NULL DEFAULT 0, igst NUMERIC(18,4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL,
  warehouse_id UUID REFERENCES inv.warehouse(id),
  return_condition TEXT NOT NULL DEFAULT 'NA' CHECK (return_condition IN ('SELLABLE','UNSELLABLE','NA')),
  UNIQUE (credit_note_id, line_no),
  CHECK (cgst = sgst)
);

CREATE TABLE IF NOT EXISTS b2b.dedup_check (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  invoice_id UUID NOT NULL REFERENCES b2b.invoice(id),
  checked_at timestamptz NOT NULL DEFAULT now(),
  candidate_source TEXT NOT NULL CHECK (candidate_source IN ('shopify_draft_order','amazon_business_order')),
  candidate_ref UUID,
  rule TEXT NOT NULL CHECK (rule IN ('external_ref_exact','amount_date_window')),
  outcome TEXT NOT NULL CHECK (outcome IN ('blocked','warning'))
);

-- ---------------------------------------------------------------- guards (REQ-180)
CREATE OR REPLACE FUNCTION b2b.tg_set_fy() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.fy := tax.india_fy(NEW.doc_date); RETURN NEW; END $$;

CREATE OR REPLACE FUNCTION b2b.tg_doc_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  allowed_after_post text[] := ARRAY['status','cancelled_at','cancelled_by','cancel_reason','cancel_credit_note_id',
                                     'irn','irn_ack_date','ewb_no','ewb_date','updated_at','revision'];
  set_once text[] := ARRAY['irn','irn_ack_date','ewb_no','ewb_date'];
  c text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status <> 'draft' THEN RAISE EXCEPTION 'B2B_DOC_IMMUTABLE' USING ERRCODE = 'P0001'; END IF;
    RETURN OLD;
  END IF;
  IF NEW.checker_id IS NOT NULL AND NEW.checker_id = NEW.maker_id THEN
    RAISE EXCEPTION 'MAKER_CHECKER_VIOLATION' USING ERRCODE = 'P0001';
  END IF;
  IF NOT ( (OLD.status = NEW.status)
        OR (OLD.status = 'draft'    AND NEW.status IN ('approved','cancelled'))
        OR (OLD.status = 'approved' AND NEW.status IN ('draft','posted','cancelled'))
        OR (OLD.status = 'posted'   AND NEW.status = 'cancelled' AND TG_TABLE_NAME = 'invoice') ) THEN
    RAISE EXCEPTION 'INVALID_STATE_TRANSITION' USING ERRCODE = 'P0001';
  END IF;
  IF OLD.status IN ('posted','cancelled') THEN
    IF (to_jsonb(NEW) - allowed_after_post) IS DISTINCT FROM (to_jsonb(OLD) - allowed_after_post) THEN
      RAISE EXCEPTION 'B2B_DOC_IMMUTABLE' USING ERRCODE = 'P0001';
    END IF;
    IF TG_TABLE_NAME = 'invoice' THEN
      FOREACH c IN ARRAY set_once LOOP
        IF (to_jsonb(OLD) ->> c) IS NOT NULL AND (to_jsonb(NEW) ->> c) IS DISTINCT FROM (to_jsonb(OLD) ->> c) THEN
          RAISE EXCEPTION 'COMPLIANCE_REF_SET_ONCE' USING ERRCODE = 'P0001';
        END IF;
      END LOOP;
      IF OLD.status = 'posted' AND NEW.status = 'cancelled' AND NOT EXISTS (
           SELECT 1 FROM b2b.credit_note cn WHERE cn.id = NEW.cancel_credit_note_id AND cn.linked_invoice_id = OLD.id
              AND cn.status = 'posted' AND cn.reason = 'invoice_cancellation' AND cn.grand_total = OLD.grand_total) THEN
        RAISE EXCEPTION 'CANCEL_REQUIRES_FULL_CREDIT_NOTE' USING ERRCODE = 'P0001';
      END IF;
    END IF;
  END IF;
  IF OLD.status = 'approved' AND NEW.status = 'draft' THEN NEW.checker_id := NULL; NEW.approved_at := NULL; END IF;
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION b2b.tg_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text;
BEGIN
  IF TG_TABLE_NAME = 'invoice_line' THEN
    SELECT status INTO s FROM b2b.invoice WHERE id = COALESCE(NEW.invoice_id, OLD.invoice_id) FOR SHARE;
  ELSE
    SELECT status INTO s FROM b2b.credit_note WHERE id = COALESCE(NEW.credit_note_id, OLD.credit_note_id) FOR SHARE;
  END IF;
  IF s <> 'draft' THEN RAISE EXCEPTION 'B2B_DOC_IMMUTABLE' USING ERRCODE = 'P0001'; END IF;
  RETURN COALESCE(NEW, OLD);
END $$;

-- Σ approved + posted credit notes per invoice line <= the invoice line (qty and taxable)
CREATE OR REPLACE FUNCTION b2b.tg_cn_bounds() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status IN ('approved','posted') AND OLD.status IS DISTINCT FROM NEW.status AND EXISTS (
       SELECT 1 FROM b2b.invoice_line il
        JOIN (SELECT cl.linked_invoice_line_id, sum(cl.qty) q, sum(cl.taxable) t
                FROM b2b.credit_note_line cl JOIN b2b.credit_note c ON c.id = cl.credit_note_id
               WHERE c.id = NEW.id OR (c.linked_invoice_id = NEW.linked_invoice_id AND c.status IN ('approved','posted'))
               GROUP BY 1) s ON s.linked_invoice_line_id = il.id
       WHERE s.q > il.qty OR s.t > il.taxable) THEN
    RAISE EXCEPTION 'CN_EXCEEDS_INVOICE' USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'tg_invoice_fy') THEN
    CREATE TRIGGER tg_invoice_fy BEFORE INSERT OR UPDATE OF doc_date ON b2b.invoice FOR EACH ROW EXECUTE FUNCTION b2b.tg_set_fy();
    CREATE TRIGGER tg_cn_fy BEFORE INSERT OR UPDATE OF doc_date ON b2b.credit_note FOR EACH ROW EXECUTE FUNCTION b2b.tg_set_fy();
    CREATE TRIGGER tg_invoice_guard BEFORE UPDATE OR DELETE ON b2b.invoice FOR EACH ROW EXECUTE FUNCTION b2b.tg_doc_guard();
    CREATE TRIGGER tg_cn_guard BEFORE UPDATE OR DELETE ON b2b.credit_note FOR EACH ROW EXECUTE FUNCTION b2b.tg_doc_guard();
    CREATE TRIGGER tg_invoice_line_guard BEFORE INSERT OR UPDATE OR DELETE ON b2b.invoice_line FOR EACH ROW EXECUTE FUNCTION b2b.tg_line_guard();
    CREATE TRIGGER tg_cn_line_guard BEFORE INSERT OR UPDATE OR DELETE ON b2b.credit_note_line FOR EACH ROW EXECUTE FUNCTION b2b.tg_line_guard();
    CREATE TRIGGER tg_cn_bounds BEFORE UPDATE OF status ON b2b.credit_note FOR EACH ROW EXECUTE FUNCTION b2b.tg_cn_bounds();
  END IF;
END $$;

-- profit sees B2B only through this view (invoices +, credit notes −; channel 'b2b')
CREATE OR REPLACE VIEW b2b.v_posted_sales_fact WITH (security_invoker = true) AS
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b'::text AS channel_code, i.doc_date AS day,
         'invoice'::text AS doc_kind, i.id AS doc_id, l.variant_id, l.qty, l.taxable, l.cgst, l.sgst, l.igst, l.foc,
         l.warehouse_id, i.currency, i.fx_rate, i.is_intercompany, i.customer_id, i.salesperson_id, i.territory_id
    FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
   WHERE i.status IN ('posted','cancelled')
  UNION ALL
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'credit_note', c.id, cl.variant_id,
         -cl.qty, -cl.taxable, -cl.cgst, -cl.sgst, -cl.igst, false, cl.warehouse_id, c.currency, 1::numeric,
         i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id
    FROM b2b.credit_note c JOIN b2b.credit_note_line cl ON cl.credit_note_id = c.id
    JOIN b2b.invoice i ON i.id = c.linked_invoice_id
   WHERE c.status = 'posted';

-- ---------------------------------------------------------------- grants and RLS (no DELETE: REQ-180)
GRANT SELECT ON tax.gst_state TO app_rw;
GRANT EXECUTE ON FUNCTION tax.india_fy(date) TO app_rw;
GRANT SELECT, INSERT, UPDATE ON tax.hsn_rate, tax.entity_setting, tax.lut,
  b2b.territory, b2b.salesperson, b2b.customer, b2b.doc_series, b2b.import_batch,
  b2b.invoice, b2b.invoice_line, b2b.credit_note, b2b.credit_note_line TO app_rw;
GRANT SELECT, INSERT ON b2b.doc_number_registry, b2b.dedup_check TO app_rw;
GRANT SELECT ON b2b.v_posted_sales_fact TO app_rw;
-- Draft lines are replaced while the parent is a draft (the line guard blocks any other delete).
GRANT DELETE ON b2b.invoice_line, b2b.credit_note_line TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['tax.hsn_rate','tax.entity_setting','tax.lut','b2b.territory','b2b.salesperson',
    'b2b.customer','b2b.doc_series','b2b.doc_number_registry','b2b.import_batch','b2b.invoice','b2b.invoice_line',
    'b2b.credit_note','b2b.credit_note_line','b2b.dedup_check'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
