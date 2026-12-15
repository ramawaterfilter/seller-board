-- WP-09 / WP-07 (replica M11a): landed-cost elements per batch (CALC-008), bundles / BOM
-- (CALC-005 allocation), product cost import and recurring cost feeds (F-C06 / F-C07, CALC-087),
-- refund settings for COGS restoration (CALC-009) and the refund booking period (CALC-082).
-- Additive only; elements, imports and feeds are evidence (no DELETE, soft delete where needed).

ALTER TABLE cost.cost_batch ADD COLUMN IF NOT EXISTS landed BOOLEAN NOT NULL DEFAULT false;   -- unit cost derived from elements
ALTER TABLE cost.cost_batch ADD COLUMN IF NOT EXISTS duty_policy TEXT NOT NULL DEFAULT 'in_cogs';
ALTER TABLE cost.cost_batch ADD COLUMN IF NOT EXISTS cost_status TEXT NOT NULL DEFAULT 'actual'; -- estimate until all elements final
ALTER TABLE cost.cost_batch ADD COLUMN IF NOT EXISTS bundle_of UUID REFERENCES cost.product_variant(id);  -- derived bundle batch
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_cost_batch_duty_policy') THEN
    ALTER TABLE cost.cost_batch ADD CONSTRAINT ck_cost_batch_duty_policy CHECK (duty_policy IN ('in_cogs','expense'));
    ALTER TABLE cost.cost_batch ADD CONSTRAINT ck_cost_batch_cost_status CHECK (cost_status IN ('actual','estimate'));
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS cost.batch_element (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  batch_id UUID NOT NULL REFERENCES cost.cost_batch(id),
  element TEXT NOT NULL CHECK (element IN ('purchase','freight','duty','insurance','inbound','other')),
  amount NUMERIC(18,4) NOT NULL,                       -- negative = supplier credit note
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  element_date DATE NOT NULL,
  final BOOLEAN NOT NULL DEFAULT false,
  note TEXT CHECK (note IS NULL OR length(note) <= 200),
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_batch_element_batch ON cost.batch_element (batch_id) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS cost.bundle_component (
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  bundle_variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  component_variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  units NUMERIC(14,4) NOT NULL CHECK (units > 0),
  updated_by UUID, updated_at timestamptz NOT NULL DEFAULT now(), revision BIGINT NOT NULL DEFAULT 1,
  PRIMARY KEY (bundle_variant_id, component_variant_id),
  CHECK (bundle_variant_id <> component_variant_id)
);

CREATE TABLE IF NOT EXISTS cost.import_batch (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  source TEXT NOT NULL CHECK (source IN ('upload','feed')),
  feed_id UUID,
  file_name TEXT NOT NULL, file_sha256 TEXT NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
  row_count INT NOT NULL DEFAULT 0, batches INT NOT NULL DEFAULT 0,
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, file_sha256)                    -- the same file is never applied twice
);

CREATE TABLE IF NOT EXISTS cost.cogs_feed (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  url TEXT NOT NULL CHECK (url ~ '^https://' AND length(url) <= 500),
  active BOOLEAN NOT NULL DEFAULT true,
  last_run_at timestamptz, last_status TEXT, last_rows INT,
  created_by UUID, created_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz
);

-- CALC-009 / CALC-082 store settings (versioned through revision + audit like other store fields)
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS refund_booking TEXT NOT NULL DEFAULT 'refund_date';
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS refunded_cogs_policy TEXT NOT NULL DEFAULT 'only_restocked';
ALTER TABLE ws.store ADD COLUMN IF NOT EXISTS pending_returns_unsellable BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE cost.product ADD COLUMN IF NOT EXISTS unsellable_recovery_pct NUMERIC(9,6) NOT NULL DEFAULT 0;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_store_refund_booking') THEN
    ALTER TABLE ws.store ADD CONSTRAINT ck_store_refund_booking CHECK (refund_booking IN ('refund_date','order_date'));
    ALTER TABLE ws.store ADD CONSTRAINT ck_store_refunded_cogs CHECK (refunded_cogs_policy IN ('only_restocked','zero_for_all'));
    ALTER TABLE cost.product ADD CONSTRAINT ck_product_recovery CHECK (unsellable_recovery_pct >= 0 AND unsellable_recovery_pct <= 1);
  END IF;
END $$;

GRANT SELECT, INSERT, UPDATE ON cost.batch_element, cost.bundle_component, cost.cogs_feed TO app_rw;
GRANT DELETE ON cost.bundle_component TO app_rw;          -- a BOM line is configuration, replaced as a set
GRANT SELECT, INSERT ON cost.import_batch TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['cost.batch_element','cost.bundle_component','cost.import_batch','cost.cogs_feed'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
