-- WP-08 report performance (audit 2026-12-18); additive.
-- order_cost_lines asks "has this order an actual payment fee?" per order line (CALC-105).
CREATE INDEX IF NOT EXISTS ix_fee_event_order ON ledger.fee_event (order_id)
  WHERE order_id IS NOT NULL;
-- data_as_of: the latest raw record per connector (freshness on every report).
CREATE INDEX IF NOT EXISTS ix_raw_payload_connector_received
  ON ing.raw_payload (connector_id, received_at DESC);
-- Fresh planner statistics: without them the planner nested-loops every order against every
-- order line (seen on a local DB whose statistics were never collected).
ANALYZE ledger.order_header, ledger.order_line, ledger.fee_event, ledger.refund_event,
  ing.raw_payload, cost.cost_batch, cost.product_variant;
