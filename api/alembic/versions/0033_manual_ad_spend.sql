-- WP-37 manual ad spend (owner request 2026-12-17; REQ-117, CALC-079). A manual ad account has a
-- name (CSV rows name it) and feeds exactly one store; its spend is csv_upload (ESTIMATE) until an
-- API connector reports it. Additive only.
ALTER TABLE ads.ad_account ADD COLUMN IF NOT EXISTS manual BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE ads.ad_account ADD COLUMN IF NOT EXISTS name TEXT;
ALTER TABLE ads.ad_account ADD COLUMN IF NOT EXISTS store_id UUID REFERENCES ws.store(id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ad_account_manual_name
  ON ads.ad_account (workspace_id, lower(name)) WHERE manual;
