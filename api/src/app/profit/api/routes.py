"""Profit reporting API (spec §6.2 profit; WP-08 / WP-32 / WP-34). Read-only GET endpoints.

Money on the wire: {"amount": "<4 dp string>", "currency": "XXX"}; ratios: 4 dp strings or
null (GV-017/019/048). Null, never zero, for missing COGS / FX (flags explain why).
Stores outside the caller's profit.read market scope are simply absent (empty result).
"""

from typing import Annotated, Literal

from app.errors import AppError
from app.platform.http.deps import current_user, selected_workspace
from app.platform.http.report_query import Filters
from app.profit.api.common import run
from app.profit.service import details, views
from app.profit.service import trends as trend_view
from fastapi import APIRouter, Depends, Query, Request

router = APIRouter(prefix="/profit", tags=["profit"])


@router.get("/summary")
async def summary(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await run(request, workspace, lambda conn: views.summary(conn, workspace, user, f))


@router.get("/tiles")
async def tiles(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await run(request, workspace, lambda conn: views.tiles(conn, workspace, user, f))


@router.get("/pnl")
async def pnl_table(
    request: Request,
    f: Annotated[Filters, Depends()],
    grain: Literal["day", "month"] = "month",
    basis: Literal["compat", "cm"] = "compat",
    compare: Literal["none", "previous", "yoy"] = "none",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await run(
        request,
        workspace,
        lambda conn: views.pnl_table(conn, workspace, user, f, grain, basis, compare),
    )


@router.get("/products")
async def product_rows(
    request: Request,
    f: Annotated[Filters, Depends()],
    group_by: Literal["sku", "store", "entity", "channel"] = "sku",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await run(
        request, workspace, lambda conn: views.product_rows(conn, workspace, user, f, group_by)
    )


@router.get("/regions")
async def region_rows(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """SCR-014 / CALC-111: rows per ship-to region (IN-KA, GB-ENG; B2B by place of supply or
    EXPORT), country-only or UNKNOWN.
    Store-level costs are allocated to a store's regions by sales share, as for products, so
    regions sum back to the P&L; costs of stores without sales stay 'unallocated'."""
    return await run(request, workspace, lambda conn: details.region_rows(conn, workspace, user, f))


@router.get("/order-items")
async def order_items(
    request: Request,
    f: Annotated[Filters, Depends()],
    q: Annotated[str, Query(max_length=80)] = "",
    region: Annotated[str, Query(max_length=20)] = "",
    sort: Literal["date", "sales", "net_profit"] = "date",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """SCR-017 orders with their own P&L: order-linked amounts plus store-level fees, ads and
    expenses allocated by sales share (CALC-023), so the orders sum back to the P&L. Excluded
    orders (inclusion rules, RTO) are not listed; refunds count in the order they belong to."""
    return await run(
        request,
        workspace,
        lambda conn: details.order_items(conn, workspace, user, f, q, region, sort, offset, limit),
    )


@router.get("/trends")
async def trends(
    request: Request,
    f: Annotated[Filters, Depends()],
    metric: str = "sales",
    compare: Literal["none", "previous", "yoy"] = "none",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """SCR-015 / REQ-014: one metric per product and month, the all-products row, a run-rate
    forecast for the current month (CALC-045, estimate) and an optional comparison window
    (REQ-118; ratios compare in points). Allocation per month as in the product table."""
    if metric not in trend_view.TREND_METRICS:
        raise AppError(400, "VALIDATION_ERROR", "Unknown metric.")
    return await run(
        request,
        workspace,
        lambda conn: trend_view.trends(conn, workspace, user, f, metric, compare),
    )
