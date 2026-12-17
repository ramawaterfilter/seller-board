-- WP-31: B2B price lists (F-M01, REQ-106; spec §3.7 b2b.price_list / b2b.price_list_item, keyed
-- to cost.product_variant as in 0018), TDS certificate references per receipt (F-M05, CALC-098:
-- TDS stays EXPECTED until a Form 16A / 26AS reference is recorded) and the B2B region key by
-- place of supply for the Map view (CALC-111). TDS rates and thresholds stay settings
-- (⚠ UNVERIFIED until CA sign-off). Additive only.

CREATE TABLE IF NOT EXISTS b2b.price_list (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  code TEXT NOT NULL CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{0,19}$'),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  currency CHAR(3) NOT NULL,
  tax_inclusive BOOLEAN NOT NULL DEFAULT false,      -- B2B list prices are ex-GST
  valid_from DATE NOT NULL, valid_to DATE,
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  UNIQUE (workspace_id, legal_entity_id, code),
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE IF NOT EXISTS b2b.price_list_item (    -- replaced items are soft-deleted, never removed
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  price_list_id UUID NOT NULL REFERENCES b2b.price_list(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  min_qty NUMERIC(14,4) NOT NULL DEFAULT 1 CHECK (min_qty > 0),
  list_price NUMERIC(18,4) NOT NULL CHECK (list_price >= 0), currency CHAR(3) NOT NULL,
  max_disc_pct NUMERIC(9,6) CHECK (max_disc_pct IS NULL OR (max_disc_pct >= 0 AND max_disc_pct <= 1)),
  valid_from DATE NOT NULL, valid_to DATE,
  created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_b2b_price_list_item ON b2b.price_list_item
  (price_list_id, variant_id, min_qty, valid_from) WHERE deleted_at IS NULL;

ALTER TABLE b2b.customer ADD COLUMN IF NOT EXISTS price_list_id UUID REFERENCES b2b.price_list(id);
ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS price_list_id UUID REFERENCES b2b.price_list(id);

-- One certificate reference per receipt, recorded once (append-only like the receipt itself).
CREATE TABLE IF NOT EXISTS b2b.tds_certificate (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  receipt_id UUID NOT NULL UNIQUE REFERENCES b2b.receipt(id),
  form TEXT NOT NULL CHECK (form IN ('16A','26AS')),
  certificate_ref TEXT NOT NULL CHECK (certificate_ref ~ '^[A-Za-z0-9/-]{1,40}$'),
  certificate_date DATE NOT NULL,
  recorded_by UUID NOT NULL REFERENCES ws."user"(id),
  created_at timestamptz NOT NULL DEFAULT now()
);

-- CALC-111: GST state code -> ISO 3166-2:IN subdivision (the keys of the region map).
ALTER TABLE tax.gst_state ADD COLUMN IF NOT EXISTS iso_code TEXT CHECK (iso_code IS NULL OR iso_code ~ '^[A-Z]{2}$');
UPDATE tax.gst_state g SET iso_code = v.iso FROM (VALUES
  ('01','JK'),('02','HP'),('03','PB'),('04','CH'),('05','UK'),('06','HR'),('07','DL'),('08','RJ'),('09','UP'),
  ('10','BR'),('11','SK'),('12','AR'),('13','NL'),('14','MN'),('15','MZ'),('16','TR'),('17','ML'),('18','AS'),
  ('19','WB'),('20','JH'),('21','OD'),('22','CG'),('23','MP'),('24','GJ'),('26','DH'),('27','MH'),('29','KA'),
  ('30','GA'),('31','LD'),('32','KL'),('33','TN'),('34','PY'),('35','AN'),('36','TG'),('37','AP'),('38','LA')
) AS v(code, iso) WHERE g.code = v.code AND g.iso_code IS DISTINCT FROM v.iso;

-- Region key of a B2B document: IN-<state> from the place of supply, IN when the state has no ISO
-- code ('97' Other Territory), EXPORT when there is no Indian place of supply (exports).
CREATE OR REPLACE FUNCTION tax.gst_region_key(pos CHAR(2)) RETURNS TEXT LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN pos IS NULL THEN 'EXPORT'
    ELSE coalesce('IN-' || (SELECT iso_code FROM tax.gst_state WHERE code = pos), 'IN') END $$;

-- Same view as 0019 plus a trailing region_key (credit notes and freight follow their invoice).
CREATE OR REPLACE VIEW b2b.v_posted_sales_fact WITH (security_invoker = true) AS
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b'::text AS channel_code, i.doc_date AS day,
         'invoice'::text AS doc_kind, i.id AS doc_id, l.variant_id, l.qty, l.taxable, l.cgst, l.sgst, l.igst, l.foc,
         l.warehouse_id, i.currency, i.fx_rate::numeric AS fx_rate, i.is_intercompany, i.customer_id, i.salesperson_id,
         i.territory_id, i.counterparty_legal_entity_id, 0::numeric AS freight_borne,
         tax.gst_region_key(i.place_of_supply) AS region_key
    FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
   WHERE i.status IN ('posted','cancelled')
  UNION ALL
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'credit_note', c.id, cl.variant_id,
         -cl.qty, -cl.taxable, -cl.cgst, -cl.sgst, -cl.igst, false, cl.warehouse_id, c.currency, i.fx_rate,
         i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, 0,
         tax.gst_region_key(i.place_of_supply)
    FROM b2b.credit_note c JOIN b2b.credit_note_line cl ON cl.credit_note_id = c.id
    JOIN b2b.invoice i ON i.id = c.linked_invoice_id
   WHERE c.status = 'posted'
  UNION ALL
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b', i.doc_date, 'freight', i.id, NULL::uuid, 0,
         i.freight_taxable, i.freight_cgst, i.freight_sgst, i.freight_igst, false, NULL::uuid, i.currency, i.fx_rate,
         i.is_intercompany, i.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, i.freight_borne,
         tax.gst_region_key(i.place_of_supply)
    FROM b2b.invoice i
   WHERE i.status IN ('posted','cancelled') AND (i.freight_taxable <> 0 OR i.freight_borne <> 0)
  UNION ALL   -- a credit note's header beyond its lines is the freight it reverses
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'freight', c.id, NULL::uuid, 0,
         -(c.taxable_total - s.taxable), -(c.cgst_total - s.cgst), -(c.sgst_total - s.sgst), -(c.igst_total - s.igst),
         false, NULL::uuid, c.currency, i.fx_rate, i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id,
         i.counterparty_legal_entity_id, 0, tax.gst_region_key(i.place_of_supply)
    FROM b2b.credit_note c JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN LATERAL (SELECT coalesce(sum(taxable), 0) taxable, coalesce(sum(cgst), 0) cgst, coalesce(sum(sgst), 0) sgst,
                         coalesce(sum(igst), 0) igst FROM b2b.credit_note_line WHERE credit_note_id = c.id) s ON true
   WHERE c.status = 'posted' AND c.taxable_total <> s.taxable;

GRANT EXECUTE ON FUNCTION tax.gst_region_key(CHAR) TO app_rw;
GRANT SELECT, INSERT, UPDATE ON b2b.price_list, b2b.price_list_item TO app_rw;
GRANT SELECT, INSERT ON b2b.tds_certificate TO app_rw;
GRANT SELECT ON b2b.v_posted_sales_fact TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['b2b.price_list','b2b.price_list_item','b2b.tds_certificate'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
