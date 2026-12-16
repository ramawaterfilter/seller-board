# ruff: noqa: E501
"""Refunds report (WP-07; SCR-034, REQ-031, REQ-167): refund lines with COGS treatment per
CALC-009 (restored for sellable returns, otherwise only the recovery share; unsellable loss
shown), booking day per CALC-082, % refunds and sellable returns on units (CALC-053 / 054).
Amounts stay in each refund's currency; units-based rates need no conversion."""

from collections import defaultdict
from decimal import Decimal
from typing import Annotated

from app.costing.domain.rules import return_cost
from app.platform.http.deps import current_user, database, selected_workspace
from app.platform.http.report_query import Filters, money, ratio
from app.profit.api.routes import _context, _range
from app.profit.domain import calcs
from app.profit.service import report
from app.profit.service.projections import refund_rows, units_sold
from fastapi import APIRouter, Depends, Request

router = APIRouter(prefix="/profit", tags=["profit"])
ZERO = Decimal(0)


@router.get("/refunds-report")
async def refunds_report(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        ids = [s["id"] for s in stores]
        rows = refund_rows(conn, workspace, ids, start, end) if ids else []
        totals: dict = defaultdict(
            lambda: {"refunded": ZERO, "restored": ZERO, "loss": ZERO, "unknown": False}
        )
        items = []
        fx = report.fx_table(conn, workspace)
        for r in rows:
            unit = r["unit_cost"]
            if unit is not None and r["cost_currency"] != r["currency"]:  # CALC-026 conversion
                found = fx.rate(r["cost_currency"], r["currency"], r["day"])
                unit = calcs.fx(unit, found[0]) if found else None
            treatment = None
            if r["qty"] and unit is not None:
                treatment = return_cost(
                    r["return_condition"],
                    unit,
                    r["qty"],
                    ZERO,
                    r["recovery_pct"],
                    policy=r["refunded_cogs_policy"],
                )
                if treatment["cogs_restored"] == 0 and r["recovery_pct"]:
                    # the recovery share comes back into stock value
                    treatment = treatment | {"cogs_restored": unit * r["qty"] * r["recovery_pct"]}
            t = totals[r["currency"]]
            t["refunded"] += r["refunded_amount"] + r["refunded_shipping"]
            if treatment:
                t["restored"] += treatment["cogs_restored"]
                t["loss"] += treatment["unsellable_loss"]
            elif r["qty"]:
                t["unknown"] = True
            items.append(
                {
                    "id": r["id"],
                    "day": r["day"],
                    "store": r["store"],
                    "order": r["external_order_id"],
                    "order_day": r["order_day"],
                    "sku": r["sku"],
                    "qty": r["qty"],
                    "condition": r["return_condition"],
                    "reason": r["reason"],
                    "principal": money(r["refunded_amount"], r["currency"], set()),
                    "shipping": money(r["refunded_shipping"], r["currency"], set()),
                    "tax": money(r["refunded_tax"], r["currency"], set()),
                    "unit_cost": money(unit, r["currency"], set()) if unit is not None else None,
                    "cogs_restored": money(treatment["cogs_restored"], r["currency"], set())
                    if treatment
                    else None,
                    "unsellable_loss": money(treatment["unsellable_loss"], r["currency"], set())
                    if treatment
                    else None,
                    "booking": r["refund_booking"],
                }
            )
        returned = sum(r["qty"] for r in rows)
        sellable = sum(r["qty"] for r in rows if r["return_condition"] == "SELLABLE")
        sold = units_sold(conn, workspace, ids, start, end) if ids else 0
        return {
            "from": start,
            "to": end,
            "items": items,
            "units": {
                "returned": returned,
                "sold": sold,
                "sellable": sellable,
                "pct_refunds": ratio(calcs.units_ratio(returned, sold)),
                "sellable_pct": ratio(calcs.units_ratio(sellable, returned)),
            },
            "totals": [
                {
                    "currency": cur,
                    "refunded": money(t["refunded"], cur, set()),
                    "cogs_restored": None if t["unknown"] else money(t["restored"], cur, set()),
                    "unsellable_loss": None if t["unknown"] else money(t["loss"], cur, set()),
                }
                for cur, t in sorted(totals.items())
            ],
        }

    async with database(request).transaction(workspace) as session:
        return await session.run_sync(build)
