-- WP-04 / F-A03 / F-A04 / REQ-003 / REQ-004: workspace-level timezone and period
-- defaults plus the store directory (name, channel, market, currency, timezone,
-- target period start per store). Additive only, data preserving.
-- 'Asia/Kolkata' is the editable India-first R0 default for new workspaces, not a
-- hard-coded marketplace fact: every value here is read back and changed at runtime.
ALTER TABLE ws.workspace ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata';
ALTER TABLE ws.workspace ADD COLUMN IF NOT EXISTS period_start_day SMALLINT NOT NULL DEFAULT 1;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_workspace_period_start_day'
                 AND conrelid='ws.workspace'::regclass) THEN
    ALTER TABLE ws.workspace ADD CONSTRAINT ck_workspace_period_start_day
      CHECK (period_start_day BETWEEN 1 AND 31);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS ws.store (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  channel TEXT NOT NULL
    CHECK (channel IN ('amazon','shopify','b2b','walmart','ebay','tiktok_shop','other')),
  market TEXT NOT NULL CHECK (length(market) BETWEEN 1 AND 64),
  currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  timezone TEXT NOT NULL CHECK (length(timezone) BETWEEN 1 AND 64),
  period_start_day SMALLINT NOT NULL DEFAULT 1 CHECK (period_start_day BETWEEN 1 AND 31),
  active BOOLEAN NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1,
  CONSTRAINT ux_store_workspace_name UNIQUE (workspace_id, name)
);
CREATE INDEX IF NOT EXISTS ix_store_workspace ON ws.store(workspace_id, name);

GRANT SELECT, INSERT, UPDATE ON ws.store TO app_rw;
-- No DELETE: stores are directory evidence; retire them with active=false instead.

ALTER TABLE ws.store ENABLE ROW LEVEL SECURITY;
ALTER TABLE ws.store FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='ws.store'::regclass
                 AND polname='workspace_isolation') THEN
    CREATE POLICY workspace_isolation ON ws.store TO app_rw
      USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
      WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;
