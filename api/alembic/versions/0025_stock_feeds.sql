-- WP-15: warehouses and location mapping are managed in the app, and stock counts can come from
-- published CSV feeds (e.g. a Google Sheet published as CSV) on a schedule. Additive only.
-- Feed locations use the existing location_map source '3pl_file'. A mapping without a warehouse
-- means "not stock" (the location is seen but never counted).
ALTER TABLE inv.location_map ALTER COLUMN warehouse_id DROP NOT NULL;
ALTER TABLE inv.location_map ADD COLUMN IF NOT EXISTS revision BIGINT NOT NULL DEFAULT 1;
ALTER TABLE inv.warehouse ADD COLUMN IF NOT EXISTS revision BIGINT NOT NULL DEFAULT 1;
-- Which source counts for the warehouse: NULL = automatic (a feed wins where an active feed's
-- location maps to it), 'shopify' or 'feed' pins it. Stock is never counted from both.
ALTER TABLE inv.warehouse ADD COLUMN IF NOT EXISTS stock_source TEXT;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_warehouse_stock_source') THEN
    ALTER TABLE inv.warehouse ADD CONSTRAINT ck_warehouse_stock_source
      CHECK (stock_source IS NULL OR stock_source IN ('shopify','feed'));
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS inv.stock_feed (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  url TEXT NOT NULL CHECK (url ~ '^https://' AND length(url) <= 500),
  active BOOLEAN NOT NULL DEFAULT true,
  interval_minutes INT NOT NULL DEFAULT 360 CHECK (interval_minutes BETWEEN 15 AND 10080),
  last_run_at timestamptz, last_status TEXT, last_rows INT,
  created_by UUID NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  revision BIGINT NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS inv.stock_feed_run (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  feed_id UUID NOT NULL REFERENCES inv.stock_feed(id),
  trigger TEXT NOT NULL CHECK (trigger IN ('manual','schedule','validate')),
  status TEXT NOT NULL,
  rows INT, snapshots INT,
  problems JSONB NOT NULL DEFAULT '[]'::jsonb,
  locations TEXT[] NOT NULL DEFAULT '{}',
  trace_id TEXT, requested_by UUID,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_stock_feed_run ON inv.stock_feed_run (feed_id, created_at DESC);

GRANT SELECT, INSERT, UPDATE ON inv.stock_feed TO app_rw;
GRANT SELECT, INSERT ON inv.stock_feed_run TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['inv.stock_feed','inv.stock_feed_run'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;

-- Scheduler claim (same style as ing.claim_sync_job): the oldest due active feed of a live
-- workspace, stamped last_run_at/'running' atomically so no second worker takes it. Runs with
-- the permissions of the person who created the feed. A crashed run is retried one interval later.
CREATE OR REPLACE FUNCTION inv.claim_due_stock_feed()
RETURNS TABLE (id uuid, workspace_id uuid, url text, created_by uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, inv AS $$
  UPDATE inv.stock_feed f SET last_run_at = now(), last_status = 'running'
  WHERE f.id = (SELECT q.id FROM inv.stock_feed q
                JOIN ws.workspace w ON w.id = q.workspace_id AND NOT w.demo_mode
                WHERE q.active AND (q.last_run_at IS NULL
                  OR q.last_run_at < now() - make_interval(mins => q.interval_minutes))
                ORDER BY q.last_run_at NULLS FIRST, q.id LIMIT 1 FOR UPDATE OF q SKIP LOCKED)
  RETURNING f.id, f.workspace_id, f.url, f.created_by
$$;
REVOKE ALL ON FUNCTION inv.claim_due_stock_feed() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION inv.claim_due_stock_feed() TO app_rw;
