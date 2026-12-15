# ruff: noqa: E501
"""B2B sales performance (WP-31 slice 31b; F-M10, SCR-127): per salesperson, territory or customer,
net sales (CALC-095, INR at the document rate), COGS on billed units and free goods (CALC-096,
period-method cost on the document date), freight borne, commercial schemes, commission per rule
(CALC-103, invoiced or collected basis), bank charges, contribution (CALC-097) and price
realisation. GST-adjusted credit notes reduce net sales; commercial (non-GST) scheme notes are
the 'schemes' line, so nothing is deducted twice."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.b2b.domain.receivables import realisation

ZERO = Decimal(0)
GROUPS = {"salesperson": "salesperson", "territory": "territory", "customer": "customer"}


def _key(row, group):
    if group == "customer":
        return row["customer_id"], row["customer"]
    if group == "territory":
        return row["territory_id"], row["territory"] or "Unassigned"
    return row["salesperson_id"], row["salesperson"] or "Unassigned"


def performance(conn, workspace, start: date, end: date, group: str = "salesperson") -> dict:
    params = {"ws": workspace, "from": start, "to": end}
    lines = (
        conn.execute(
            text("""
        SELECT i.id AS invoice_id, i.customer_id, i.salesperson_id, i.territory_id, i.fx_rate,
               c.legal_name AS customer, sp.display_name AS salesperson, t.name AS territory,
               l.qty, l.list_price, l.taxable, l.foc, cb.unit_cost
        FROM b2b.invoice i JOIN b2b.invoice_line l ON l.invoice_id = i.id
        JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN b2b.salesperson sp ON sp.id = i.salesperson_id LEFT JOIN b2b.territory t ON t.id = i.territory_id
        LEFT JOIN LATERAL (SELECT b.unit_cost FROM cost.cost_batch b
            WHERE b.workspace_id = i.workspace_id AND b.variant_id = l.variant_id AND b.currency = 'INR'
              AND (b.store_id IS NULL OR b.store_id = i.store_id) AND b.deleted_at IS NULL AND b.receipt_date <= i.doc_date
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC LIMIT 1) cb ON true
        WHERE i.workspace_id = :ws AND i.status IN ('posted','cancelled') AND i.doc_date BETWEEN :from AND :to"""),
            params,
        )
        .mappings()
        .all()
    )
    heads = (
        conn.execute(
            text("""
        SELECT i.id, i.customer_id, i.salesperson_id, i.territory_id, i.fx_rate, i.freight_taxable, i.freight_borne,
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
            text("""
        SELECT n.taxable_total, n.gst_adjusted, n.reason, i.fx_rate, i.customer_id, i.salesperson_id, i.territory_id,
               c.legal_name AS customer, sp.display_name AS salesperson, t.name AS territory,
               COALESCE((SELECT sum(cl.qty * COALESCE(cb.unit_cost, 0)) FROM b2b.credit_note_line cl
                 JOIN b2b.invoice_line il ON il.id = cl.linked_invoice_line_id
                 LEFT JOIN LATERAL (SELECT b.unit_cost FROM cost.cost_batch b WHERE b.workspace_id = n.workspace_id
                   AND b.variant_id = cl.variant_id AND b.currency = 'INR' AND b.deleted_at IS NULL AND b.receipt_date <= i.doc_date
                   ORDER BY (b.store_id IS NULL), b.receipt_date DESC LIMIT 1) cb ON true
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
            text("""
        SELECT i.customer_id, i.salesperson_id, i.territory_id, c.legal_name AS customer, sp.display_name AS salesperson,
               t.name AS territory, sum(a.allocated_amount * r.fx_rate) AS paid, sum(a.bank_charges_allocated * r.fx_rate) AS charges
        FROM b2b.receipt_allocation a JOIN b2b.receipt r ON r.id = a.receipt_id JOIN b2b.invoice i ON i.id = a.invoice_id
        JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN b2b.salesperson sp ON sp.id = i.salesperson_id LEFT JOIN b2b.territory t ON t.id = i.territory_id
        WHERE a.workspace_id = :ws AND r.receipt_date BETWEEN :from AND :to AND r.reversal_of IS NULL
          AND NOT EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id)
        GROUP BY 1, 2, 3, 4, 5, 6"""),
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

    def blank():
        return {
            "net_sales": ZERO,
            "list_value": ZERO,
            "line_value": ZERO,
            "cogs": ZERO,
            "free_goods": ZERO,
            "freight_borne": ZERO,
            "schemes": ZERO,
            "collected": ZERO,
            "bank_charges": ZERO,
            "invoices": set(),
            "cogs_missing": False,
            "salesperson_id": None,
        }

    agg: dict = defaultdict(blank)
    for ln in lines:
        k = _key(ln, group)
        g = agg[k]
        g["salesperson_id"] = ln["salesperson_id"]
        g["invoices"].add(ln["invoice_id"])
        fx = ln["fx_rate"]
        if ln["foc"]:
            g["free_goods"] += ln["qty"] * (ln["unit_cost"] or ZERO)
        else:
            g["net_sales"] += ln["taxable"] * fx
            g["list_value"] += ln["qty"] * ln["list_price"] * fx
            g["line_value"] += ln["taxable"] * fx
            g["cogs"] += ln["qty"] * (ln["unit_cost"] or ZERO)
        g["cogs_missing"] |= ln["unit_cost"] is None
    for h in heads:
        g = agg[_key(h, group)]
        g["net_sales"] += h["freight_taxable"] * h["fx_rate"]
        g["freight_borne"] += h["freight_borne"] * h["fx_rate"]
    for n in notes:
        g = agg[_key(n, group)]
        if n["gst_adjusted"]:
            g["net_sales"] -= n["taxable_total"] * n["fx_rate"]
            g["cogs"] -= n["returned_cost"]  # sellable returns restore cost (CALC-009 analogue)
        else:
            g["schemes"] += n["taxable_total"] * n["fx_rate"]
    for c in collected:
        g = agg[_key(c, group)]
        g["collected"] += c["paid"] or ZERO
        g["bank_charges"] += c["charges"] or ZERO
    rows = []
    for (key, label), g in agg.items():
        rule = (
            next((r for r in rules if r["salesperson_id"] in (g["salesperson_id"], None)), None)
            if group == "salesperson"
            else None
        )
        commission = (
            None
            if rule is None
            else rule["rate"] * (g["net_sales"] if rule["basis"] == "invoiced" else g["collected"])
        )
        cost = None if g["cogs_missing"] else g["cogs"] + g["free_goods"]
        contribution = (
            None
            if cost is None
            else (
                g["net_sales"]
                - cost
                - g["freight_borne"]
                - g["schemes"]
                - (commission or ZERO)
                - g["bank_charges"]
            )
        )
        rows.append(
            {
                "key": key,
                "label": label,
                "invoices": len(g["invoices"]),
                "net_sales": g["net_sales"],
                "cogs": None if g["cogs_missing"] else g["cogs"],
                "free_goods": None if g["cogs_missing"] else g["free_goods"],
                "freight_borne": g["freight_borne"],
                "schemes": g["schemes"],
                "commission": commission,
                "commission_basis": rule["basis"] if rule else None,
                "collected": g["collected"],
                "bank_charges": g["bank_charges"],
                "contribution": contribution,
                "margin": None
                if contribution is None or g["net_sales"] == 0
                else contribution / g["net_sales"],
                "realisation": realisation(g["line_value"], g["list_value"]),
            }
        )
    rows.sort(key=lambda r: r["net_sales"], reverse=True)
    return {"group": group, "from": start, "to": end, "currency": "INR", "items": rows}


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


def add_rule(conn, workspace, user_id, body: dict):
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
