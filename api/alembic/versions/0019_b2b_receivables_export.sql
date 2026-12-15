-- WP-31 slice 31b (replica M8b): receivables (receipts with TDS and bank charges, allocations,
-- CALC-098), export invoices with FX realisation (CALC-099), stock deduction on dispatch
-- (CALC-092 / CALC-096, behind a setting), commission rules (CALC-103) and B2B in the P&L
-- through b2b.v_posted_sales_fact (CALC-095 / CALC-101). Settings marked ⚠ need CA
-- confirmation. Receipts are append-only: a reversal is a new row. Additive only.

ALTER TABLE tax.entity_setting ADD COLUMN IF NOT EXISTS tds_194q_rate NUMERIC(9,6) NOT NULL DEFAULT 0.001;
ALTER TABLE tax.entity_setting ADD COLUMN IF NOT EXISTS tds_threshold NUMERIC(18,4) NOT NULL DEFAULT 5000000;
ALTER TABLE tax.entity_setting ADD COLUMN IF NOT EXISTS msme_payment_days INT NOT NULL DEFAULT 45;
ALTER TABLE tax.entity_setting ADD COLUMN IF NOT EXISTS export_realisation_months INT NOT NULL DEFAULT 9;

CREATE TABLE IF NOT EXISTS b2b.policy (               -- management estimates (⚠ accounting policy)
  legal_entity_id UUID PRIMARY KEY REFERENCES ws.legal_entity(id),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  dso_window_days INT NOT NULL DEFAULT 90 CHECK (dso_window_days BETWEEN 1 AND 730),
  ecl_matrix JSONB NOT NULL DEFAULT '{"0-30": "0.005", "31-45": "0.01", "46-60": "0.05", "61-90": "0.10", ">90": "0.25"}'::jsonb,
  stock_deduction BOOLEAN NOT NULL DEFAULT false,      -- F-M09: write dispatch movements at posting
  updated_by UUID, updated_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1
);

ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS shipping_bill_no TEXT CHECK (shipping_bill_no IS NULL OR shipping_bill_no ~ '^[A-Za-z0-9/-]{1,20}$');
ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS shipping_bill_date DATE;
ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS port_code TEXT CHECK (port_code IS NULL OR port_code ~ '^[A-Z0-9]{3,10}$');
ALTER TABLE b2b.invoice ADD COLUMN IF NOT EXISTS realisation_due_date DATE;

-- Shipping-bill references join the set-once compliance references of a posted invoice.
CREATE OR REPLACE FUNCTION b2b.tg_doc_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  allowed_after_post text[] := ARRAY['status','cancelled_at','cancelled_by','cancel_reason','cancel_credit_note_id',
                                     'irn','irn_ack_date','ewb_no','ewb_date','shipping_bill_no','shipping_bill_date',
                                     'port_code','updated_at','revision'];
  set_once text[] := ARRAY['irn','irn_ack_date','ewb_no','ewb_date','shipping_bill_no','shipping_bill_date','port_code'];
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

CREATE TABLE IF NOT EXISTS b2b.receipt (                -- append-only; a reversal is a new row
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  customer_id UUID NOT NULL REFERENCES b2b.customer(id),
  receipt_date DATE NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('bank_transfer','cheque','upi','card','cash','other')),
  bank_ref TEXT CHECK (bank_ref IS NULL OR length(bank_ref) <= 60),
  amount_received NUMERIC(18,4) NOT NULL CHECK (amount_received >= 0),
  currency CHAR(3) NOT NULL,
  fx_rate NUMERIC(20,10) NOT NULL DEFAULT 1 CHECK (fx_rate > 0),   -- receipt rate to INR (CALC-099)
  tds_withheld NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (tds_withheld >= 0),
  tds_section TEXT,
  bank_charges NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (bank_charges >= 0),
  reversal_of UUID REFERENCES b2b.receipt(id),
  reason TEXT,
  maker_id UUID NOT NULL REFERENCES ws."user"(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (amount_received + tds_withheld + bank_charges > 0),
  CHECK (reversal_of IS NULL OR reason IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_b2b_receipt_reversal ON b2b.receipt (reversal_of) WHERE reversal_of IS NOT NULL;

CREATE TABLE IF NOT EXISTS b2b.receipt_allocation (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  receipt_id UUID NOT NULL REFERENCES b2b.receipt(id),
  invoice_id UUID NOT NULL REFERENCES b2b.invoice(id),
  allocated_amount NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (allocated_amount >= 0),
  tds_allocated NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (tds_allocated >= 0),
  bank_charges_allocated NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (bank_charges_allocated >= 0),
  fx_gain_loss NUMERIC(18,4) NOT NULL DEFAULT 0, fx_gain_loss_currency CHAR(3) NOT NULL DEFAULT 'INR',
  currency CHAR(3) NOT NULL,
  UNIQUE (receipt_id, invoice_id)
);

-- Allocations only to posted invoices, never more than the receipt, never below zero outstanding.
CREATE OR REPLACE FUNCTION b2b.tg_allocation_bounds() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE inv record; settled numeric; credited numeric; rec record; used numeric;
BEGIN
  SELECT status, grand_total INTO inv FROM b2b.invoice WHERE id = NEW.invoice_id FOR SHARE;
  IF inv.status <> 'posted' THEN RAISE EXCEPTION 'ALLOCATION_INVOICE_NOT_POSTED' USING ERRCODE = 'P0001'; END IF;
  SELECT amount_received, tds_withheld, bank_charges INTO rec FROM b2b.receipt WHERE id = NEW.receipt_id;
  SELECT coalesce(sum(allocated_amount + tds_allocated + bank_charges_allocated), 0) INTO used
    FROM b2b.receipt_allocation WHERE receipt_id = NEW.receipt_id;
  IF used + NEW.allocated_amount + NEW.tds_allocated + NEW.bank_charges_allocated
     > rec.amount_received + rec.tds_withheld + rec.bank_charges THEN
    RAISE EXCEPTION 'ALLOCATION_EXCEEDS_RECEIPT' USING ERRCODE = 'P0001';
  END IF;
  SELECT coalesce(sum(a.allocated_amount + a.tds_allocated + a.bank_charges_allocated), 0) INTO settled
    FROM b2b.receipt_allocation a JOIN b2b.receipt r ON r.id = a.receipt_id
   WHERE a.invoice_id = NEW.invoice_id AND r.reversal_of IS NULL
     AND NOT EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id);
  SELECT coalesce(sum(grand_total), 0) INTO credited FROM b2b.credit_note
   WHERE linked_invoice_id = NEW.invoice_id AND status = 'posted';
  IF settled + NEW.allocated_amount + NEW.tds_allocated + NEW.bank_charges_allocated > inv.grand_total - credited THEN
    RAISE EXCEPTION 'ALLOCATION_EXCEEDS_OUTSTANDING' USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'tg_allocation_bounds') THEN
    CREATE TRIGGER tg_allocation_bounds BEFORE INSERT ON b2b.receipt_allocation
      FOR EACH ROW EXECUTE FUNCTION b2b.tg_allocation_bounds();
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS b2b.commission_rule (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  legal_entity_id UUID NOT NULL REFERENCES ws.legal_entity(id),
  salesperson_id UUID REFERENCES b2b.salesperson(id),       -- NULL = any salesperson
  basis TEXT NOT NULL CHECK (basis IN ('invoiced','collected')),
  rate NUMERIC(9,6) NOT NULL CHECK (rate >= 0 AND rate <= 1),
  valid_from DATE NOT NULL, valid_to DATE,
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

-- B2B stores charge GST on top of the taxable value.
UPDATE ws.store SET tax_basis = 'exclusive' WHERE channel = 'b2b' AND tax_basis <> 'exclusive';

-- Profit reads B2B only here: invoice lines (+), credit-note lines (−) and document freight
-- (header-level taxable freight and freight borne), all in the document currency with its rate.
CREATE OR REPLACE VIEW b2b.v_posted_sales_fact WITH (security_invoker = true) AS
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b'::text AS channel_code, i.doc_date AS day,
         'invoice'::text AS doc_kind, i.id AS doc_id, l.variant_id, l.qty, l.taxable, l.cgst, l.sgst, l.igst, l.foc,
         l.warehouse_id, i.currency, i.fx_rate::numeric AS fx_rate, i.is_intercompany, i.customer_id, i.salesperson_id,
         i.territory_id, i.counterparty_legal_entity_id, 0::numeric AS freight_borne
    FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
   WHERE i.status IN ('posted','cancelled')
  UNION ALL
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'credit_note', c.id, cl.variant_id,
         -cl.qty, -cl.taxable, -cl.cgst, -cl.sgst, -cl.igst, false, cl.warehouse_id, c.currency, i.fx_rate,
         i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, 0
    FROM b2b.credit_note c JOIN b2b.credit_note_line cl ON cl.credit_note_id = c.id
    JOIN b2b.invoice i ON i.id = c.linked_invoice_id
   WHERE c.status = 'posted'
  UNION ALL
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b', i.doc_date, 'freight', i.id, NULL::uuid, 0,
         i.freight_taxable, i.freight_cgst, i.freight_sgst, i.freight_igst, false, NULL::uuid, i.currency, i.fx_rate,
         i.is_intercompany, i.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, i.freight_borne
    FROM b2b.invoice i
   WHERE i.status IN ('posted','cancelled') AND (i.freight_taxable <> 0 OR i.freight_borne <> 0)
  UNION ALL   -- a credit note's header beyond its lines is the freight it reverses
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'freight', c.id, NULL::uuid, 0,
         -(c.taxable_total - s.taxable), -(c.cgst_total - s.cgst), -(c.sgst_total - s.sgst), -(c.igst_total - s.igst),
         false, NULL::uuid, c.currency, i.fx_rate, i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id,
         i.counterparty_legal_entity_id, 0
    FROM b2b.credit_note c JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN LATERAL (SELECT coalesce(sum(taxable), 0) taxable, coalesce(sum(cgst), 0) cgst, coalesce(sum(sgst), 0) sgst,
                         coalesce(sum(igst), 0) igst FROM b2b.credit_note_line WHERE credit_note_id = c.id) s ON true
   WHERE c.status = 'posted' AND c.taxable_total <> s.taxable;

-- CALC-100 override: when a checker declared the posted B2B invoice the source of truth, the
-- matching Shopify draft-order / Amazon Business order leaves channel sales (derived, replayable).
CREATE OR REPLACE VIEW b2b.v_channel_order_exclusion WITH (security_invoker = true) AS
  SELECT workspace_id, legal_entity_id, external_ref, id AS invoice_id
    FROM b2b.invoice
   WHERE status = 'posted' AND dedup_status = 'overridden' AND external_ref IS NOT NULL;

GRANT SELECT, INSERT ON b2b.receipt, b2b.receipt_allocation TO app_rw;
GRANT SELECT, INSERT, UPDATE ON b2b.policy, b2b.commission_rule TO app_rw;
GRANT SELECT ON b2b.v_posted_sales_fact, b2b.v_channel_order_exclusion TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['b2b.policy','b2b.receipt','b2b.receipt_allocation','b2b.commission_rule'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
