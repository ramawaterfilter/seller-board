-- WP-12 / WP-35 (replica M9): Shopify raw -> ledger normalisation state, incremental sync cursor,
-- webhook receipts (HMAC-verified, deduplicated by X-Shopify-Webhook-Id; topic metadata only, never
-- the body) and GDPR requests (customers/data_request, customers/redact, shop/redact, S24) recorded
-- for handling within 30 days. Raw stays append-only; normalisation is replayable. Additive only.

ALTER TABLE ing.connector ADD COLUMN IF NOT EXISTS sync_cursor timestamptz;       -- max order updatedAt seen
ALTER TABLE ing.connector ADD COLUMN IF NOT EXISTS sync_due BOOLEAN NOT NULL DEFAULT false;  -- a webhook asked for a sync
ALTER TABLE ing.connector ADD COLUMN IF NOT EXISTS normalized_at timestamptz;
ALTER TABLE ing.connector ADD COLUMN IF NOT EXISTS normalize_summary JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS ing.webhook_receipt (
  workspace_id UUID NOT NULL,
  connector_id UUID NOT NULL,
  webhook_id TEXT NOT NULL CHECK (length(webhook_id) BETWEEN 1 AND 100),
  topic TEXT NOT NULL CHECK (topic ~ '^[a-z_]+/[a-z_]+$'),
  received_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (connector_id, webhook_id),
  FOREIGN KEY (workspace_id, connector_id) REFERENCES ing.connector(workspace_id, id)
);

CREATE TABLE IF NOT EXISTS ing.gdpr_request (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL,
  connector_id UUID NOT NULL,
  topic TEXT NOT NULL CHECK (topic IN ('customers/data_request','customers/redact','shop/redact')),
  webhook_id TEXT NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  due_by timestamptz NOT NULL,                          -- 30 days (S24)
  handled_at timestamptz, handled_by UUID, notes TEXT,
  UNIQUE (connector_id, webhook_id),
  FOREIGN KEY (workspace_id, connector_id) REFERENCES ing.connector(workspace_id, id)
);

GRANT SELECT, INSERT ON ing.webhook_receipt TO app_rw;
-- A same-day re-sync refreshes that day's Shopify stock count (snapshots stay one per day).
GRANT UPDATE ON inv.stock_snapshot TO app_rw;
GRANT SELECT, INSERT, UPDATE ON ing.gdpr_request TO app_rw;
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['ing.webhook_receipt','ing.gdpr_request'] LOOP
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=tbl::regclass AND polname='workspace_isolation') THEN
      EXECUTE format('CREATE POLICY workspace_isolation ON %s TO app_rw USING
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid) WITH CHECK
        (workspace_id=NULLIF(current_setting(''app.workspace_id'',true),'''')::uuid)', tbl);
    END IF;
  END LOOP;
END $$;
-- An unauthenticated webhook names its connector in the URL; this lets the receiver read that
-- one connector row (to find its workspace and verify the HMAC) and nothing else.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='ing.connector'::regclass AND polname='webhook_lookup') THEN
    CREATE POLICY webhook_lookup ON ing.connector FOR SELECT TO app_rw
      USING (id = NULLIF(current_setting('app.webhook_connector', true), '')::uuid);
  END IF;
END $$;
