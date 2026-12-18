"""Period close routes (WP-07; REQ-174; spec §6.2 GET/POST /periods, close, reopen).
profit.read (all markets) reads; finance.period.close materializes and closes,
finance.period.reopen reopens (CSRF, demo read-only and grants from require_permission;
a missing grant is 404). Writes take the row revision in the body or If-Match.
Months are per store (REQ-174, owner decision 2026-12-17)."""

from uuid import UUID

from app.platform.http.deps import database, require_permission, selected_workspace
from app.workspace.service import periods as service
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter(tags=["periods"])
CLOSE = require_permission("finance.period.close", product="*", market="*")
REOPEN = require_permission("finance.period.reopen", product="*", market="*")
# per-store rows, late postings and drift are store figures: profit.read over every market
READ = require_permission("profit.read", product="*", market="*")


class PeriodBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_key: str
    store_id: UUID


class RevisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


@router.get("/periods")
async def periods(
    request: Request,
    store: UUID | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await service.list_periods(database(request), workspace, store)


@router.post("/periods", status_code=201)
async def create_period(
    body: PeriodBody, request: Request, workspace=Depends(selected_workspace), user=Depends(CLOSE)
):
    return await service.create(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.period_key,
        body.store_id,
    )


@router.post("/periods/{period_id}/close")
async def close_period(
    period_id: UUID,
    body: RevisionBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(CLOSE),
):
    return await service.close(
        database(request), workspace, user["id"], request.state.trace_id, period_id, body.revision
    )


@router.post("/periods/{period_id}/reopen")
async def reopen_period(
    period_id: UUID,
    body: RevisionBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(REOPEN),
):
    return await service.reopen(
        database(request), workspace, user["id"], request.state.trace_id, period_id, body.revision
    )


@router.get("/periods/{period_id}/drift")
async def period_drift(
    period_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await service.drift(database(request), workspace, period_id)
