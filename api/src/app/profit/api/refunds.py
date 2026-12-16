"""Refunds report (WP-07; SCR-034, REQ-031, REQ-167): refund lines with COGS treatment per
CALC-009 (restored for sellable returns, otherwise only the recovery share; unsellable loss
shown), booking day per CALC-082, % refunds and sellable returns on units (CALC-053 / 054).
Amounts stay in each refund's currency; units-based rates need no conversion."""

from typing import Annotated

from app.platform.http.deps import current_user, selected_workspace
from app.platform.http.report_query import Filters
from app.profit.api.common import run
from app.profit.service import refunds
from fastapi import APIRouter, Depends, Request

router = APIRouter(prefix="/profit", tags=["profit"])


@router.get("/refunds-report")
async def refunds_report(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await run(
        request, workspace, lambda conn: refunds.refunds_report(conn, workspace, user, f)
    )
