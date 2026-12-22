-- WP-31 / CALC-096 (calculation audit 2026-12-22): b2b.v_posted_sales_fact also carries the
-- credit-note line's return_condition so the profit book can restore COGS for sellable
-- returns exactly as SCR-127 performance does (compat / CM agree). Additive: one column
-- appended; every other column keeps its position and type.

CREATE OR REPLACE VIEW b2b.v_posted_sales_fact WITH (security_invoker = true) AS
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b'::text AS channel_code, i.doc_date AS day,
         'invoice'::text AS doc_kind, i.id AS doc_id, l.variant_id, l.qty, l.taxable, l.cgst, l.sgst, l.igst, l.foc,
         l.warehouse_id, i.currency, i.fx_rate::numeric AS fx_rate, i.is_intercompany, i.customer_id, i.salesperson_id,
         i.territory_id, i.counterparty_legal_entity_id, 0::numeric AS freight_borne,
         tax.gst_region_key(i.place_of_supply) AS region_key, NULL::text AS return_condition
    FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
   WHERE i.status IN ('posted','cancelled')
  UNION ALL
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'credit_note', c.id, cl.variant_id,
         -cl.qty, -cl.taxable, -cl.cgst, -cl.sgst, -cl.igst, false, cl.warehouse_id, c.currency, i.fx_rate,
         i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, 0,
         tax.gst_region_key(i.place_of_supply), cl.return_condition
    FROM b2b.credit_note c JOIN b2b.credit_note_line cl ON cl.credit_note_id = c.id
    JOIN b2b.invoice i ON i.id = c.linked_invoice_id
   WHERE c.status = 'posted'
  UNION ALL
  SELECT i.workspace_id, i.legal_entity_id, i.store_id, 'b2b', i.doc_date, 'freight', i.id, NULL::uuid, 0,
         i.freight_taxable, i.freight_cgst, i.freight_sgst, i.freight_igst, false, NULL::uuid, i.currency, i.fx_rate,
         i.is_intercompany, i.customer_id, i.salesperson_id, i.territory_id, i.counterparty_legal_entity_id, i.freight_borne,
         tax.gst_region_key(i.place_of_supply), NULL::text
    FROM b2b.invoice i
   WHERE i.status IN ('posted','cancelled') AND (i.freight_taxable <> 0 OR i.freight_borne <> 0)
  UNION ALL   -- a credit note's header beyond its lines is the freight it reverses
  SELECT c.workspace_id, c.legal_entity_id, c.store_id, 'b2b', c.doc_date, 'freight', c.id, NULL::uuid, 0,
         -(c.taxable_total - s.taxable), -(c.cgst_total - s.cgst), -(c.sgst_total - s.sgst), -(c.igst_total - s.igst),
         false, NULL::uuid, c.currency, i.fx_rate, i.is_intercompany, c.customer_id, i.salesperson_id, i.territory_id,
         i.counterparty_legal_entity_id, 0, tax.gst_region_key(i.place_of_supply), NULL::text
    FROM b2b.credit_note c JOIN b2b.invoice i ON i.id = c.linked_invoice_id
    JOIN LATERAL (SELECT coalesce(sum(taxable), 0) taxable, coalesce(sum(cgst), 0) cgst, coalesce(sum(sgst), 0) sgst,
                         coalesce(sum(igst), 0) igst FROM b2b.credit_note_line WHERE credit_note_id = c.id) s ON true
   WHERE c.status = 'posted' AND c.taxable_total <> s.taxable;

GRANT SELECT ON b2b.v_posted_sales_fact TO app_rw;
