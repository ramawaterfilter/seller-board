# ruff: noqa: E501
"""B2B sales performance (WP-31 slice 31b; F-M10, SCR-127): per salesperson, territory or customer,
net sales (CALC-095, in the entity's base currency: INR at the document rate, or the document
currency of a VAT_SELLER entity, CC-002; one row per group x currency, never summed across), COGS on billed units and free goods (CALC-096,
period-method cost on the document date), freight borne, commercial schemes, commission per rule
(CALC-103, invoiced or collected basis), bank charges, contribution (CALC-097) and price
realisation. GST-adjusted credit notes reduce net sales; commercial (non-GST) scheme notes are
the 'schemes' line, so nothing is deducted twice. SQL in repo/performance.py."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.b2b.domain.receivables import commission as commission_of
from app.b2b.domain.receivables import realisation
from app.b2b.repo import performance as repo
from app.errors import AppError
from app.profit.service.report import today_in

ZERO = Decimal(0)
GROUPS = {"salesperson": "salesperson", "territory": "territory", "customer": "customer"}


def _key(row, group):
    if group == "customer":
        return row["customer_id"], row["customer"], row["currency"]
    if group == "territory":
        return row["territory_id"], row["territory"] or "Unassigned", row["currency"]
    return row["salesperson_id"], row["salesperson"] or "Unassigned", row["currency"]


def performance(conn, workspace, start: date, end: date, group: str = "salesperson") -> dict:
    lines, heads, notes, collected, rules = repo.facts(conn, workspace, start, end)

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
    for (key, label, currency), g in agg.items():
        rule = (
            next((r for r in rules if r["salesperson_id"] in (g["salesperson_id"], None)), None)
            if group == "salesperson"
            else None
        )
        commission = (
            None
            if rule is None
            else commission_of(rule["rate"], rule["basis"], g["net_sales"], g["collected"])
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
                "currency": currency,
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
    currencies = {r["currency"] for r in rows}
    return {
        "group": group,
        "from": start,
        "to": end,
        "currency": currencies.pop() if len(currencies) == 1 else None,  # else per row
        "items": rows,
    }


def list_rules(conn, workspace) -> list[dict]:
    return repo.list_rules(conn, workspace)


def add_rule(conn, workspace, user_id, body: dict):
    return repo.insert_rule(conn, workspace, user_id, body)


def period(start: date | None, end: date | None) -> tuple[date, date]:
    """Defaults to the Indian financial year to date (India time), computed here, not in the browser."""
    today = today_in("Asia/Kolkata")
    end = end or today
    start = start or date(today.year if today.month >= 4 else today.year - 1, 4, 1)
    if end < start:
        raise AppError(400, "VALIDATION_ERROR", "The end date is before the start date.")
    return start, end
