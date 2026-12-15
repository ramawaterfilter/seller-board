-- WP-36: targets and budget vs actual (F-B15, REQ-082, CALC-107, SCR-131), spec §3.11.
-- Deviation from §3.11: no consolidation_group_id (no ws.consolidation_group table exists; the
-- 'consolidated' scope is the whole workspace). 'mer' is not a target metric yet.
-- The approved version is locked per fiscal year (profit.target_lock). Additive only; targets
-- are upserted (revision-checked) and never deleted (no DELETE grant).
CREATE SCHEMA IF NOT EXISTS profit;
GRANT USAGE ON SCHEMA profit TO app_rw;

CREATE TABLE IF NOT EXISTS profit.target (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  scope_type TEXT NOT NULL
      CHECK (scope_type IN ('consolidated','entity','channel','store','salesperson','territory')),
  legal_entity_id UUID REFERENCES ws.legal_entity(id),
  channel_code TEXT REFERENCES ws.channel(code),
  store_id UUID REFERENCES ws.store(id),
  salesperson_id UUID REFERENCES b2b.salesperson(id),
  territory_id UUID REFERENCES b2b.territory(id),
  metric_code TEXT NOT NULL CHECK (metric_code IN
      ('sales','net_sales','gross_profit','net_profit','ad_spend','orders','units','b2b_collections')),
  period_grain TEXT NOT NULL DEFAULT 'month' CHECK (period_grain IN ('month','quarter','year')),
  period_key TEXT NOT NULL CHECK (period_key ~ '^\d{4}(-(0[1-9]|1[0-2])|-Q[1-4])?$'),
  version TEXT NOT NULL DEFAULT 'budget' CHECK (version IN ('budget','forecast','stretch')),
  target_value NUMERIC(18,4) NOT NULL CHECK (target_value >= 0),
  currency CHAR(3) CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),   -- NULL for counts
  created_by UUID NOT NULL REFERENCES ws."user"(id),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  UNIQUE NULLS NOT DISTINCT (workspace_id, scope_type, legal_entity_id, channel_code, store_id,
                             salesperson_id, territory_id, metric_code, period_grain, period_key, version)
);

CREATE TABLE IF NOT EXISTS profit.target_lock (
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  fiscal_year TEXT NOT NULL CHECK (fiscal_year ~ '^\d{4}$'),
  version TEXT NOT NULL CHECK (version IN ('budget','forecast','stretch')),
  locked_by UUID NOT NULL REFERENCES ws."user"(id),
  locked_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, fiscal_year, version)
);

GRANT SELECT, INSERT, UPDATE ON profit.target TO app_rw;
GRANT SELECT, INSERT ON profit.target_lock TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['profit.target','profit.target_lock'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
