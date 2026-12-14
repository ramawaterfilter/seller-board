-- WP-35 (replica M5d): order inclusion rules by status / channel / tag (F-D15, CALC-090,
-- GV-130) evaluated at projection (every order stays in the ledger and in raw); rules may
-- mark matched orders as RTO (CALC-104, GV-118: sale excluded, costs retained); return
-- cost profiles with per-country surcharges (F-D14, CALC-077, GV-101). Additive.
ALTER TABLE ledger.order_header ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS cost.order_inclusion_rule (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID REFERENCES ws.store(id),                 -- NULL = all stores
  rule_type TEXT NOT NULL CHECK (rule_type IN ('status','channel','tag')),
  value TEXT NOT NULL CHECK (length(value) BETWEEN 1 AND 120),
  retain_costs BOOLEAN NOT NULL DEFAULT true,           -- excluded orders keep their costs
  treat_as_rto BOOLEAN NOT NULL DEFAULT false,          -- RTO: return leg costed too
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (NOT treat_as_rto OR retain_costs)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_order_inclusion_rule ON cost.order_inclusion_rule
  (workspace_id, coalesce(store_id, '00000000-0000-0000-0000-000000000000'::uuid), rule_type, value)
  WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS cost.return_cost_profile (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  store_id UUID REFERENCES ws.store(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  return_ship_per_item NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (return_ship_per_item >= 0),
  proc_per_package NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (proc_per_package >= 0),
  proc_per_item NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (proc_per_item >= 0),
  starts_on DATE NOT NULL, ends_on DATE,
  created_by UUID,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1, deleted_at timestamptz,
  CHECK (ends_on IS NULL OR ends_on >= starts_on)
);

-- Destination-country surcharge per returned order; set when the profile is created.
CREATE TABLE IF NOT EXISTS cost.return_surcharge (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  profile_id UUID NOT NULL REFERENCES cost.return_cost_profile(id),
  country CHAR(2) NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
  amount NUMERIC(18,4) NOT NULL CHECK (amount >= 0),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  UNIQUE (profile_id, country)
);

GRANT SELECT, INSERT, UPDATE ON cost.order_inclusion_rule, cost.return_cost_profile TO app_rw;
GRANT SELECT, INSERT ON cost.return_surcharge TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['cost.order_inclusion_rule','cost.return_cost_profile','cost.return_surcharge'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
