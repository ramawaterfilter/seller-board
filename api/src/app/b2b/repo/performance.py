# ruff: noqa: E501
"""Sales-performance facts over posted / cancelled invoices, posted credit notes and live
receipt allocations (with the period cost from cost.cost_batch in the entity's base currency), and
b2b.commission_rule. base currency: INR for GST entities, the document currency for VAT documents."""

from decimal import Decimal

from sqlalchemy import text

BASE = "CASE WHEN i.supply_type = 'vat' THEN i.currency ELSE 'INR' END"


def facts(conn, workspace, start, end):
    """(invoice lines, invoice heads, credit notes, collections, commission rules) in the period."""
    params = {"ws": workspace, "from": start, "to": end}
    lines = (
        conn.execute(
            text(f"""
        SELECT i.id AS invoice_id, i.customer_id, i.salesperson_id, i.territory_id, i.fx_rate, {BASE} AS currency,
               c.legal_name AS customer, sp.display_name AS salesperson, t.name AS territory,
               l.qty, l.list_price, l.taxable, l.foc, cb.unit_cost
        FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
        JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN b2b.salesperson sp ON sp.id = i.salesperson_id LEFT JOIN b2b.territory t ON t.id = i.territory_id
        LEFT JOIN LATERAL (SELECT b.unit_cost FROM cost.cost_batch b
            WHERE b.workspace_id = i.workspace_id AND b.variant_id = l.variant_id AND b.currency = {BASE}
              AND (b.store_id IS NULL OR b.store_id = i.store_id) AND b.deleted_at IS NULL AND b.receipt_date <= i.doc_date
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC LIMIT 1) cb ON true
        WHERE i.workspace_id = :ws AND i.status IN ('posted','cancelled') AND i.doc_date BETWEEN :from AND :to"""),
            params,
        )
        .mappings()
        .all()
    )
    heads = (
        conn.execute(
            text(f"""
        SELECT i.id, i.customer_id, i.salesperson_id, i.territory_id, i.fx_rate, {BASE} AS currency, i.freight_taxable, i.freight_borne,
               c.legal_name AS customer, sp.display_name AS salesperson, t.name AS territory
        FROM b2b.invoice i JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN b2b.salesperson sp ON sp.id = i.salesperson_id LEFT JOIN b2b.territory t ON t.id = i.territory_id
        WHERE i.workspace_id = :ws AND i.status IN ('posted','cancelled') AND i.doc_date BETWEEN :from AND :to"""),
            params,
        )
        .mappings()
        .all()
    )
    notes = (
        conn.execute(
            text(f"""
        SELECT n.taxable_total, n.gst_adjusted, n.reason, i.fx_rate, {BASE} AS currency, i.customer_id, i.salesperson_id, i.territory_id,
               c.legal_name AS customer, sp.display_name AS salesperson, t.name AS territory,
               COALESCE((SELECT sum(cl.qty * COALESCE(cb.unit_cost, 0)) FROM b2b.credit_note_line cl
                 JOIN b2b.invoice_line il ON il.id = cl.linked_invoice_line_id
                 LEFT JOIN LATERAL (SELECT b.unit_cost FROM cost.cost_batch b WHERE b.workspace_id = n.workspace_id
                   AND b.variant_id = cl.variant_id AND b.currency = {BASE} AND b.deleted_at IS NULL AND b.receipt_date <= i.doc_date
                   ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC LIMIT 1) cb ON true
                 WHERE cl.credit_note_id = n.id AND cl.return_condition = 'SELLABLE'), 0) AS returned_cost
        FROM b2b.credit_note n JOIN b2b.invoice i ON i.id = n.linked_invoice_id JOIN b2b.customer c ON c.id = n.customer_id
        LEFT JOIN b2b.salesperson sp ON sp.id = i.salesperson_id LEFT JOIN b2b.territory t ON t.id = i.territory_id
        WHERE n.workspace_id = :ws AND n.status = 'posted' AND n.doc_date BETWEEN :from AND :to"""),
            params,
        )
        .mappings()
        .all()
    )
    collected = (
        conn.execute(
            text(f"""
        SELECT i.customer_id, i.salesperson_id, i.territory_id, c.legal_name AS customer, sp.display_name AS salesperson,
               t.name AS territory, {BASE} AS currency, sum(a.allocated_amount * r.fx_rate) AS paid, sum(a.bank_charges_allocated * r.fx_rate) AS charges
        FROM b2b.receipt_allocation a JOIN b2b.receipt r ON r.id = a.receipt_id JOIN b2b.invoice i ON i.id = a.invoice_id
        JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN b2b.salesperson sp ON sp.id = i.salesperson_id LEFT JOIN b2b.territory t ON t.id = i.territory_id
        WHERE a.workspace_id = :ws AND r.receipt_date BETWEEN :from AND :to AND r.reversal_of IS NULL
          AND NOT EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id)
        GROUP BY 1, 2, 3, 4, 5, 6, 7"""),
            params,
        )
        .mappings()
        .all()
    )
    rules = (
        conn.execute(
            text("""SELECT salesperson_id, basis, rate FROM b2b.commission_rule WHERE workspace_id = :ws
                AND valid_from <= :to AND (valid_to IS NULL OR valid_to >= :from) ORDER BY salesperson_id NULLS LAST"""),
            params,
        )
        .mappings()
        .all()
    )

    return lines, heads, notes, collected, rules


def list_rules(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""SELECT r.id, r.salesperson_id, sp.display_name AS salesperson, r.basis, r.rate, r.valid_from, r.valid_to
                FROM b2b.commission_rule r LEFT JOIN b2b.salesperson sp ON sp.id = r.salesperson_id
                WHERE r.workspace_id = :ws ORDER BY r.valid_from DESC"""),
            {"ws": workspace},
        ).mappings()
    ]


def insert_rule(conn, workspace, user_id, body: dict):
    return conn.execute(
        text("""INSERT INTO b2b.commission_rule (workspace_id, legal_entity_id, salesperson_id, basis, rate, valid_from,
                valid_to, created_by) VALUES (:ws, :e, :sp, :b, :r, :f, :t, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "sp": body.get("salesperson_id"),
            "b": body["basis"],
            "r": Decimal(body["rate"]),
            "f": body["valid_from"],
            "t": body.get("valid_to"),
            "u": user_id,
        },
    ).scalar_one()
