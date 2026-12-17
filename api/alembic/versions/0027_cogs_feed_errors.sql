-- WP-09 (REQ-027, F-C07): the row errors of a cost feed's last run (first 200; row, field, code,
-- message; no cell values), so the Feeds screen shows why a run failed. Additive only; the
-- table's workspace RLS (0021) already applies. EAN / UPC need no column: cost.sku_map has them.
ALTER TABLE cost.cogs_feed ADD COLUMN IF NOT EXISTS last_errors JSONB NOT NULL DEFAULT '[]'::jsonb;
