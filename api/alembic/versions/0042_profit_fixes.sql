-- 0042 (issue hunt 2027-01-02, WP-08 / WP-31 / WP-13):
-- P1: b2b.v_posted_sales_fact admits a cancelled invoice only if it had been posted (its credit
--     note reverses it); a draft that was cancelled before posting never was a sale.
-- P6: the payment gateway behind an order (Shopify transaction gateway, lower case) so a
--     payment-fee rule can be gateway-specific (CALC-022); NULL = unknown / not recorded.
ALTER TABLE ledger.order_header ADD COLUMN IF NOT EXISTS payment_gateway TEXT
  CHECK (payment_gateway IS NULL OR (length(payment_gateway) BETWEEN 1 AND 60 AND payment_gateway = lower(payment_gateway)));
ALTER TABLE cost.payment_fee_rule ADD COLUMN IF NOT EXISTS gateway TEXT
  CHECK (gateway IS NULL OR (length(gateway) BETWEEN 1 AND 60 AND gateway = lower(gateway)));
-- Orders already in the ledger take the gateway from the raw they were written from (first
-- successful transaction), once; nothing else on the row moves.
UPDATE ledger.order_header h SET payment_gateway = left(lower(t.gateway), 60)
  FROM ing.raw_payload rp,
       LATERAL (SELECT x->>'gateway' AS gateway FROM jsonb_array_elements(rp.body->'transactions') x
                 WHERE x->>'status' = 'SUCCESS' AND nullif(x->>'gateway', '') IS NOT NULL LIMIT 1) t
 WHERE rp.id = h.raw_payload_id AND h.payment_gateway IS NULL
   AND jsonb_typeof(rp.body->'transactions') = 'array';

CREATE OR REPLACE VIEW b2b.v_posted_sales_fact WITH (security_invoker = true) AS
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b'::text AS channel_code, i.doc_date AS day,
         'invoice'::text AS doc_kind, i.id AS doc_id, l.variant_id, l.qty, l.taxable, l.cgst, l.sgst, l.igst, l.foc,
         l.warehouse_id, i.currency, i.fx_rate::numeric AS fx_rate, i.is_intercompany, i.customer_id, i.salesperson_id,
         i.territory_id, i.counterparty_legal_entity_id, 0::numeric AS freight_borne,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END AS region_key,
         NULL::text AS return_condition, l.vat,
         CASE WHEN i.supply_type = 'vat' THEN i.currency ELSE 'INR' END AS base_currency
    FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
    JOIN ws.legal_entity e ON e.id = i.legal_entity_id
   WHERE (i.status = 'posted' OR (i.status = 'cancelled' AND i.posted_at IS NOT NULL))
  UNION ALL
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'credit_note', c.id, cl.variant_id,
         -cl.qty, -cl.taxable, -cl.cgst, -cl.sgst, -cl.igst, false, cl.warehouse_id, c.currency, i.fx_rate,
         i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, 0,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END,
         cl.return_condition, -cl.vat, CASE WHEN i.supply_type = 'vat' THEN i.currency ELSE 'INR' END
    FROM b2b.credit_note c JOIN b2b.credit_note_line cl ON cl.credit_note_id = c.id
    JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN ws.legal_entity e ON e.id = i.legal_entity_id
   WHERE c.status = 'posted'
  UNION ALL
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b', i.doc_date, 'freight', i.id, NULL::uuid, 0,
         i.freight_taxable, i.freight_cgst, i.freight_sgst, i.freight_igst, false, NULL::uuid, i.currency, i.fx_rate,
         i.is_intercompany, i.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, i.freight_borne,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END,
         NULL::text, i.freight_vat, CASE WHEN i.supply_type = 'vat' THEN i.currency ELSE 'INR' END
    FROM b2b.invoice i JOIN ws.legal_entity e ON e.id = i.legal_entity_id
   WHERE (i.status = 'posted' OR (i.status = 'cancelled' AND i.posted_at IS NOT NULL)) AND (i.freight_taxable <> 0 OR i.freight_borne <> 0)
  UNION ALL   -- a credit note's header beyond its lines is the freight it reverses
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'freight', c.id, NULL::uuid, 0,
         -(c.taxable_total - s.taxable), -(c.cgst_total - s.cgst), -(c.sgst_total - s.sgst), -(c.igst_total - s.igst),
         false, NULL::uuid, c.currency, i.fx_rate, i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id,
         i.counterparty_legal_entity_id, 0,
         CASE WHEN i.supply_type = 'vat' THEN e.country::text ELSE tax.gst_region_key(i.place_of_supply) END,
         NULL::text, -(c.vat_total - s.vat), CASE WHEN i.supply_type = 'vat' THEN i.currency ELSE 'INR' END
    FROM b2b.credit_note c JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN ws.legal_entity e ON e.id = i.legal_entity_id
    JOIN LATERAL (SELECT coalesce(sum(taxable), 0) taxable, coalesce(sum(cgst), 0) cgst, coalesce(sum(sgst), 0) sgst,
                         coalesce(sum(igst), 0) igst, coalesce(sum(vat), 0) vat
                    FROM b2b.credit_note_line WHERE credit_note_id = c.id) s ON true
   WHERE c.status = 'posted' AND c.taxable_total <> s.taxable;
GRANT SELECT ON b2b.v_posted_sales_fact TO app_rw;
