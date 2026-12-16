# ruff: noqa: E501  (the handler docstring is the published OpenAPI description)
"""B2B sales performance API (WP-31 slice 31b; SCR-127): per salesperson, territory or customer,
with commission rules."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from app.b2b.api.common import APPROVE, READ
from app.b2b.api.schemas import RuleBody
from app.b2b.service import performance
from app.platform.http.deps import selected_workspace
from app.platform.http.records import run_read, run_write

router = APIRouter(prefix="/b2b", tags=["b2b"])


@router.get("/performance")
async def performance_view(
    request: Request,
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    group: Literal["salesperson", "territory", "customer"] = "salesperson",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Defaults to the Indian financial year to date (India time), computed here, not in the browser."""
    start, end = performance.period(start, end)
    return await run_read(
        request,
        workspace,
        lambda c: performance.performance(c, workspace, start, end, group)
        | {"rules": performance.list_rules(c, workspace)},
    )


@router.post("/commission-rules", status_code=201)
async def add_rule(
    body: RuleBody, request: Request, workspace=Depends(selected_workspace), user=Depends(APPROVE)
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: {"id": performance.add_rule(c, workspace, user["id"], data)},
        "b2b.commission_rule_added",
        "commission_rule",
        after=data,
    )
