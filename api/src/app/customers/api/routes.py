"""Customer economics API (WP-14; SCR-050/051/052/132). Reads need profit.read (customer
value is profit data); cycle settings need costing.write. Buyers appear only as pseudonyms
(market + hashed id prefix). No attribution, campaigns or contact data (v0.3)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.customers.api.schemas import CycleBody, CyclePatch
from app.customers.service import cycles, reports
from app.platform.http.deps import database, require_permission, selected_workspace
from app.platform.http.report_query import Filters

router = APIRouter(prefix="/customers", tags=["customers"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
Window = Literal["current", "3", "6", "12", "24", "36", "48"]


@router.get("/ltv")
async def ltv_overview(
    request: Request,
    f: Annotated[Filters, Depends()],
    window: Window = "current",
    products: Literal["short", "long"] = "short",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-050: CALC-084 window set, the buyers in it and product value per trailing window
    (CALC-033); windows reaching before the available history are flagged incomplete."""
    return await reports.ltv_overview(database(request), workspace, user["id"], f, window, products)


@router.get("/cohorts")
async def cohort_table(
    request: Request,
    f: Annotated[Filters, Depends()],
    metric: Literal["retention", "sales", "contribution"] = "retention",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-051: acquisition-month cohorts up to today (CALC-033..036). CAC uses all
    advertising in the cohort month (no attribution); payback counts the acquisition month
    as month 1 on contribution before ads; incomplete months are IMMATURE."""
    return await reports.cohort_table(database(request), workspace, user["id"], f, metric)


@router.get("/repeat")
async def repeat_report(
    request: Request,
    f: Annotated[Filters, Depends()],
    window: Window = "current",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-052 by brand: buyers, repeat buyers (2+ orders in the window), orders per repeat
    buyer, and repeat sales (each buyer's 2nd and later orders ever). Repeat orders are never
    labelled subscriptions: no contract source is connected (REQ-172, F-F04 CONDITIONAL)."""
    return await reports.repeat_report(database(request), workspace, user["id"], f, window)


@router.get("/replenishment")
async def replenishment(
    request: Request,
    f: Annotated[Filters, Depends()],
    horizon: Annotated[int, Query(ge=0, le=180)] = 30,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-132 / CALC-106: per configured product, buyers whose next purchase falls due
    within `horizon` days (or is overdue and not yet repurchased) and the repurchase rate
    over purchases whose cycle plus grace has already passed."""
    return await reports.replenishment(database(request), workspace, user["id"], f, horizon)


@router.post("/replenishment-cycles", status_code=201)
async def create_cycle(
    body: CycleBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    row = await cycles.create(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.variant_id,
        body.cycle_days,
        body.grace_days,
    )
    return dict(row)


@router.patch("/replenishment-cycles/{cycle_id}")
async def update_cycle(
    cycle_id: UUID,
    body: CyclePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await cycles.update(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        cycle_id,
        body.model_dump(exclude_unset=True),
    )
    return dict(row)


@router.delete("/replenishment-cycles/{cycle_id}", status_code=204)
async def delete_cycle(
    cycle_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await cycles.delete(
        database(request), workspace, user["id"], request.state.trace_id, cycle_id, revision
    )
