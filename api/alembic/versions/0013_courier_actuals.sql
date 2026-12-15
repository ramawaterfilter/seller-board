-- WP-35 (replica M5e): CON-32 courier / 3PL actual charges from files (F-D16 CONDITIONAL,
-- CALC-105 GV-117, CALC-104 GV-118; spec §3.8). Canonical CSV layout only until provider
-- layouts are confirmed (DISC-33 / DISC-39); gated by RCI_COURIER_ACTUALS. Consignee columns
-- are dropped at parse. ing.courier_file is the raw record of each upload (redacted rows):
-- ing.connector only admits CON-05, and widening that CHECK needs change control, so
-- courier tables carry no connector_id yet (BLOCKER noted in STATUS). Additive.
CREATE TABLE IF NOT EXISTS ing.courier_file (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),        -- unmatched cost lands on this store
  provider_code TEXT NOT NULL CHECK (provider_code ~ '^[a-z][a-z0-9_]{1,29}$'),
  file_name TEXT NOT NULL CHECK (length(file_name) BETWEEN 1 AND 200),
  file_sha256 TEXT NOT NULL,
  rows JSONB NOT NULL,                                   -- allow-listed columns only
  dropped_columns TEXT[] NOT NULL DEFAULT '{}',
  uploaded_by UUID, received_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, file_sha256)
);

CREATE TABLE IF NOT EXISTS ing.courier_invoice (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  provider_code TEXT NOT NULL, invoice_no TEXT NOT NULL, invoice_date DATE NOT NULL,
  invoice_total NUMERIC(18,4), currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  line_sum NUMERIC(18,4) NOT NULL DEFAULT 0, variance NUMERIC(18,4),
  footing_status TEXT NOT NULL DEFAULT 'no_header_total'
    CHECK (footing_status IN ('balanced','unbalanced','no_header_total')),
  file_id UUID NOT NULL REFERENCES ing.courier_file(id),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, provider_code, invoice_no)
);

CREATE TABLE IF NOT EXISTS ing.courier_charge (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  courier_invoice_id UUID NOT NULL REFERENCES ing.courier_invoice(id),
  file_id UUID NOT NULL REFERENCES ing.courier_file(id),
  provider_code TEXT NOT NULL, invoice_no TEXT NOT NULL, invoice_date DATE NOT NULL,
  awb TEXT, order_ref TEXT,                              -- normalised; at least one present
  forward_charge NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (forward_charge >= 0),
  return_charge NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (return_charge >= 0),
  cod_charge NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (cod_charge >= 0),
  rto_charge NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (rto_charge >= 0),
  other_charge NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (other_charge >= 0),
  other_charge_label TEXT,
  gst_on_charges NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (gst_on_charges >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  charged_weight_g INT CHECK (charged_weight_g IS NULL OR charged_weight_g >= 0),
  declared_weight_g INT CHECK (declared_weight_g IS NULL OR declared_weight_g >= 0),
  zone TEXT, payment_type TEXT CHECK (payment_type IN ('prepaid','cod','unknown')),
  shipment_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (shipment_status IN ('delivered','rto','in_transit','lost','unknown')),
  pickup_date DATE, closed_date DATE,
  line_hash TEXT NOT NULL,
  match_status TEXT NOT NULL DEFAULT 'unmatched'
    CHECK (match_status IN ('matched','unmatched','ambiguous','manual','disputed','ignored')),
  match_method TEXT CHECK (match_method IN ('awb','order_ref','awb_and_order_ref','manual')),
  matched_order_id UUID REFERENCES ledger.order_header(id),
  first_seen_at timestamptz NOT NULL DEFAULT now(), matched_at timestamptz,
  revision BIGINT NOT NULL DEFAULT 1, updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (awb IS NOT NULL OR order_ref IS NOT NULL),
  CHECK (match_status NOT IN ('matched','manual') OR matched_order_id IS NOT NULL),
  UNIQUE (workspace_id, provider_code, invoice_no, line_hash)
);
CREATE INDEX IF NOT EXISTS ix_courier_charge_order ON ing.courier_charge (matched_order_id);
CREATE INDEX IF NOT EXISTS ix_courier_charge_status ON ing.courier_charge (workspace_id, match_status);

CREATE TABLE IF NOT EXISTS ledger.fulfilment_tracking (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID NOT NULL REFERENCES ws.store(id),
  order_id UUID NOT NULL REFERENCES ledger.order_header(id),
  awb TEXT NOT NULL,                                     -- normalised: upper, no spaces / hyphens
  carrier TEXT, provider_code TEXT,
  source TEXT NOT NULL CHECK (source IN ('shopify_fulfillment','courier_file','3pl_file','manual')),
  shipped_ts timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (store_id, awb, order_id)
);
CREATE INDEX IF NOT EXISTS ix_fulfilment_tracking_awb ON ledger.fulfilment_tracking (workspace_id, awb);

GRANT SELECT, INSERT ON ing.courier_file, ledger.fulfilment_tracking TO app_rw;
GRANT SELECT, INSERT, UPDATE ON ing.courier_invoice, ing.courier_charge TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['ing.courier_file','ing.courier_invoice','ing.courier_charge',
                             'ledger.fulfilment_tracking'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
