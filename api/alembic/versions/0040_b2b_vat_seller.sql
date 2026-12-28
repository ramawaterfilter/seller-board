-- WP-31 / CC-002 (owner decision 2026-12-28): B2B documents for VAT_SELLER entities.
-- A legal entity carries a tax regime (canonical CALC-113 enum); a VAT_SELLER entity invoices in
-- its B2B store's currency with one VAT rate per line from the effective-dated tax.vat_rate master
-- (maker != checker, like tax.hsn_rate). VAT is its own bucket (vat columns, supply_type 'vat');
-- CGST/SGST/IGST stay 0 on VAT documents. Additive: new columns default 0 / NULL; three GST-only
-- CHECKs are widened (dropped and re-added under a name, no data touched); NOT NULLs are relaxed.
-- Tax treatment UNVERIFIED until accountant sign-off.

-- ---- tax masters ---------------------------------------------------------------------------
ALTER TABLE tax.entity_setting ADD COLUMN IF NOT EXISTS tax_regime TEXT NOT NULL DEFAULT 'GST_SELLER';
ALTER TABLE tax.entity_setting ADD COLUMN IF NOT EXISTS vat_number TEXT;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_entity_setting_regime') THEN
    ALTER TABLE tax.entity_setting ADD CONSTRAINT ck_entity_setting_regime
      CHECK (tax_regime IN ('VAT_SELLER','GST_SELLER','CONSUMPTION_TAX','SALES_TAX_MF','MF_VAT'));
    ALTER TABLE tax.entity_setting ADD CONSTRAINT ck_entity_setting_vat_number
      CHECK (vat_number IS NULL OR length(vat_number) BETWEEN 1 AND 20);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS tax.vat_rate (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  code TEXT NOT NULL CHECK (code ~ '^[A-Z0-9_]{1,16}$'),            -- STD, RED, ZERO, ...
  description TEXT,
  rate NUMERIC(9,6) NOT NULL CHECK (rate >= 0 AND rate <= 1),
  effective_from DATE NOT NULL, effective_to DATE,
  source_note TEXT NOT NULL CHECK (length(source_note) BETWEEN 1 AND 300),
  maker_id UUID NOT NULL REFERENCES ws."user"(id), checker_id UUID REFERENCES ws."user"(id),
  approved_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  CHECK (effective_to IS NULL OR effective_to >= effective_from),
  CHECK (checker_id IS NULL OR checker_id <> maker_id),
  CONSTRAINT ex_vat_rate_overlap EXCLUDE USING gist (legal_entity_id WITH =, code WITH =,
    daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&)
);
GRANT SELECT, INSERT, UPDATE ON tax.vat_rate TO app_rw;
ALTER TABLE tax.vat_rate ENABLE ROW LEVEL SECURITY;
ALTER TABLE tax.vat_rate FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid = 'tax.vat_rate'::regclass AND polname = 'workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON tax.vat_rate TO app_rw USING
      (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid) WITH CHECK
      (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;

-- ---- customers -----------------------------------------------------------------------------
ALTER TABLE b2b.customer ADD COLUMN IF NOT EXISTS vat_number TEXT;

-- ---- invoices ------------------------------------------------------------------------------
ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS vat_total NUMERIC(18,4) NOT NULL DEFAULT 0;
ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS freight_vat NUMERIC(18,4) NOT NULL DEFAULT 0;
ALTER TABLE b2b.invoice ALTER COLUMN supplier_state_code DROP NOT NULL;
DO $$ DECLARE c record; BEGIN
  -- the GST-only CHECKs (0018 unnamed, or re-tightened by a downgrade): supply_type list, INR currency
  FOR c IN SELECT conname FROM pg_constraint WHERE conrelid = 'b2b.invoice'::regclass AND contype = 'c'
             AND pg_get_constraintdef(oid) NOT LIKE '%''vat''%'
             AND (pg_get_constraintdef(oid) LIKE '%''intra_state''%'
                  OR pg_get_constraintdef(oid) LIKE '%currency = ''INR''%') LOOP
    EXECUTE format('ALTER TABLE b2b.invoice DROP CONSTRAINT %I', c.conname);
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_invoice_supply_type') THEN
    ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_supply_type
      CHECK (supply_type IN ('intra_state','inter_state','export_lut','export_igst','sez_lut','sez_igst','vat'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_invoice_currency') THEN
    ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_currency
      CHECK (doc_type = 'export_invoice' OR supply_type = 'vat' OR currency = 'INR');
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_invoice_vat_bucket') THEN
    ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_vat_bucket
      CHECK (supply_type = 'vat' OR (vat_total = 0 AND freight_vat = 0));
    ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_gst_bucket
      CHECK (supply_type <> 'vat' OR (cgst_total = 0 AND sgst_total = 0 AND igst_total = 0
             AND freight_cgst = 0 AND freight_sgst = 0 AND freight_igst = 0
             AND supplier_state_code IS NULL AND place_of_supply IS NULL AND doc_type = 'invoice'));
    ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_supplier_state
      CHECK (supply_type = 'vat' OR supplier_state_code IS NOT NULL);
  END IF;
END $$;

ALTER TABLE b2b.invoice_line ADD COLUMN IF NOT EXISTS vat NUMERIC(18,4) NOT NULL DEFAULT 0;
ALTER TABLE b2b.invoice_line ADD COLUMN IF NOT EXISTS tax_code TEXT;
ALTER TABLE b2b.invoice_line ADD COLUMN IF NOT EXISTS vat_rate_id UUID REFERENCES tax.vat_rate(id);
ALTER TABLE b2b.invoice_line ALTER COLUMN hsn DROP NOT NULL;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_line_tax_key') THEN
    ALTER TABLE b2b.invoice_line ADD CONSTRAINT ck_line_tax_key
      CHECK (hsn IS NOT NULL OR tax_code IS NOT NULL);
    ALTER TABLE b2b.invoice_line ADD CONSTRAINT ck_line_tax_code
      CHECK (tax_code IS NULL OR tax_code ~ '^[A-Z0-9_]{1,16}$');
    ALTER TABLE b2b.invoice_line ADD CONSTRAINT ck_line_vat_bucket
      CHECK (vat = 0 OR (cgst = 0 AND sgst = 0 AND igst = 0));
  END IF;
END $$;

-- ---- credit notes --------------------------------------------------------------------------
ALTER TABLE b2b.credit_note ADD COLUMN IF NOT EXISTS vat_total NUMERIC(18,4) NOT NULL DEFAULT 0;
ALTER TABLE b2b.credit_note_line ADD COLUMN IF NOT EXISTS vat NUMERIC(18,4) NOT NULL DEFAULT 0;
ALTER TABLE b2b.credit_note_line ADD COLUMN IF NOT EXISTS tax_code TEXT;
ALTER TABLE b2b.credit_note_line ALTER COLUMN hsn DROP NOT NULL;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_cn_vat_adjusted') THEN
    ALTER TABLE b2b.credit_note ADD CONSTRAINT ck_cn_vat_adjusted CHECK (gst_adjusted OR vat_total = 0);
    ALTER TABLE b2b.credit_note_line ADD CONSTRAINT ck_cn_line_tax_key
      CHECK (hsn IS NOT NULL OR tax_code IS NOT NULL);
    ALTER TABLE b2b.credit_note_line ADD CONSTRAINT ck_cn_line_vat_bucket
      CHECK (vat = 0 OR (cgst = 0 AND sgst = 0 AND igst = 0));
  END IF;
END $$;

-- ---- posted sales fact: + vat (appended), region_key = entity country for VAT documents ----
CREATE OR REPLACE VIEW b2b.v_posted_sales_fact WITH (security_invoker = true) AS
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b'::text AS channel_code, i.doc_date AS day,
         'invoice'::text AS doc_kind, i.id AS doc_id, l.variant_id, l.qty, l.taxable, l.cgst, l.sgst, l.igst, l.foc,
         l.warehouse_id, i.currency, i.fx_rate::numeric AS fx_rate, i.is_intercompany, i.customer_id, i.salesperson_id,
         i.territory_id, i.counterparty_legal_entity_id, 0::numeric AS freight_borne,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END AS region_key,
         NULL::text AS return_condition, l.vat
    FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
    JOIN ws.legal_entity e ON e.id = i.legal_entity_id
   WHERE i.status IN ('posted','cancelled')
  UNION ALL
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'credit_note', c.id, cl.variant_id,
         -cl.qty, -cl.taxable, -cl.cgst, -cl.sgst, -cl.igst, false, cl.warehouse_id, c.currency, i.fx_rate,
         i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, 0,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END,
         cl.return_condition, -cl.vat
    FROM b2b.credit_note c JOIN b2b.credit_note_line cl ON cl.credit_note_id = c.id
    JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN ws.legal_entity e ON e.id = i.legal_entity_id
   WHERE c.status = 'posted'
  UNION ALL
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b', i.doc_date, 'freight', i.id, NULL::uuid, 0,
         i.freight_taxable, i.freight_cgst, i.freight_sgst, i.freight_igst, false, NULL::uuid, i.currency, i.fx_rate,
         i.is_intercompany, i.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, i.freight_borne,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END,
         NULL::text, i.freight_vat
    FROM b2b.invoice i JOIN ws.legal_entity e ON e.id = i.legal_entity_id
   WHERE i.status IN ('posted','cancelled') AND (i.freight_taxable <> 0 OR i.freight_borne <> 0)
  UNION ALL   -- a credit note's header beyond its lines is the freight it reverses
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'freight', c.id, NULL::uuid, 0,
         -(c.taxable_total - s.taxable), -(c.cgst_total - s.cgst), -(c.sgst_total - s.sgst), -(c.igst_total - s.igst),
         false, NULL::uuid, c.currency, i.fx_rate, i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id,
         i.counterparty_legal_entity_id, 0,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END,
         NULL::text, -(c.vat_total - s.vat)
    FROM b2b.credit_note c JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN ws.legal_entity e ON e.id = i.legal_entity_id
    JOIN LATERAL (SELECT coalesce(sum(taxable), 0) taxable, coalesce(sum(cgst), 0) cgst, coalesce(sum(sgst), 0) sgst,
                         coalesce(sum(igst), 0) igst, coalesce(sum(vat), 0) vat
                    FROM b2b.credit_note_line WHERE credit_note_id = c.id) s ON true
   WHERE c.status = 'posted' AND c.taxable_total <> s.taxable;

GRANT SELECT ON b2b.v_posted_sales_fact TO app_rw;
