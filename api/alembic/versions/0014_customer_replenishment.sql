-- WP-14 (replica M6a): customer economics are computed on read from the ledger; the only
-- stored setting is the replenishment cycle per product (F-F06, CALC-106, GV-119): due date
-- = last purchase + cycle_days; a repurchase within cycle + grace counts. Additive.
CREATE SCHEMA IF NOT EXISTS cust;
GRANT USAGE ON SCHEMA cust TO app_rw;

CREATE TABLE IF NOT EXISTS cust.replenishment_cycle (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  variant_id UUID NOT NULL REFERENCES cost.product_variant(id),
  cycle_days INT NOT NULL CHECK (cycle_days BETWEEN 1 AND 1095),
  grace_days INT NOT NULL DEFAULT 14 CHECK (grace_days BETWEEN 0 AND 365),
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_replenishment_cycle_variant
  ON cust.replenishment_cycle (workspace_id, variant_id) WHERE deleted_at IS NULL;

GRANT SELECT, INSERT, UPDATE ON cust.replenishment_cycle TO app_rw;
ALTER TABLE cust.replenishment_cycle ENABLE ROW LEVEL SECURITY;
ALTER TABLE cust.replenishment_cycle FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='cust.replenishment_cycle'::regclass
                 AND polname='workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON cust.replenishment_cycle TO app_rw
      USING (workspace_id=NULLIF(current_setting('app.workspace_id',true),'')::uuid)
      WITH CHECK (workspace_id=NULLIF(current_setting('app.workspace_id',true),'')::uuid);
  END IF;
END $$;
