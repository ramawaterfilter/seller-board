"""Inventory planner (SCR-060), stock history (SCR-064) and warehouses (WP-15)."""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.inventory.api.common import READ, money, num
from app.inventory.service import planner as service
from app.platform.http.deps import database, selected_workspace
from app.platform.http.report_query import Filters

router = APIRouter(prefix="/inventory", tags=["inventory"])
MONEY_KEYS = (
    "unit_cost",
    "price",
    "profit_per_unit",
    "stock_value",
    "potential_sales",
    "potential_profit",
    "funds_needed",
    "sales_at_risk",
    "profit_at_risk",
    "missed_profit",
    "profit_forecast_30",
)
NUMBER_KEYS = ("velocity", "days_of_cover", "days_until_next_order")


@router.get("/planner")
async def inventory_planner(
    request: Request,
    f: Annotated[Filters, Depends()],
    warehouse: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-060: stock, pipeline, weighted velocity, cover, next order, reorder and money."""
    rows, whs, currency, today = await service.planner_page(
        database(request), workspace, user["id"], f, warehouse
    )
    items = []
    for r in rows:
        out = {k: v for k, v in r.items() if k not in MONEY_KEYS + NUMBER_KEYS}
        out.update({k: money(r[k], currency) for k in MONEY_KEYS})
        out.update({k: num(r[k]) for k in NUMBER_KEYS})
        items.append(out)

    def total(k):
        return sum((r[k] for r in rows if r[k] is not None), Decimal(0))

    return {
        "currency": currency,
        "as_of": today,
        "warehouses": [{k: w[k] for k in ("id", "code", "name", "kind", "locations")} for w in whs],
        "items": items,
        "totals": {
            "stock_value": money(total("stock_value"), currency),
            "funds_needed": money(total("funds_needed"), currency),
            "missed_profit": money(total("missed_profit"), currency),
            "reorder_now": sum(1 for r in rows if r["status"] == "REORDER_NOW"),
            "unknown_value": sum(1 for r in rows if r["stock_value"] is None),
        },
    }


@router.get("/history")
async def stock_history(
    request: Request,
    f: Annotated[Filters, Depends()],
    warehouse: str = "",
    variant: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-064: reconciliation per warehouse and product over the period (CALC-040) and the
    daily stock series of one warehouse / product when both are given."""
    start, end, rows, series, whs = await service.history_page(
        database(request), workspace, user["id"], f, warehouse, variant
    )
    return {
        "from": start,
        "to": end,
        "items": rows,
        "series": series,
        "warehouses": [{"id": w["id"], "code": w["code"], "name": w["name"]} for w in whs],
    }


@router.get("/warehouses")
async def warehouses(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    keys = ("id", "code", "name", "kind", "stores", "locations")
    rows = await service.warehouse_list(database(request), workspace)
    return {"items": [{k: w[k] for k in keys} for w in rows]}
