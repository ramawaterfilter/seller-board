-- WP-12 (CON-05): the order name people use (Shopify Order.name, e.g. #1001) next to the provider
-- id. external_reference stays reserved for the CALC-100 draft-order / PO reference. Additive only.
ALTER TABLE ledger.order_header ADD COLUMN IF NOT EXISTS order_name TEXT;
