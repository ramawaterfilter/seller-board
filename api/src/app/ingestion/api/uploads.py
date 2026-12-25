"""Marketplace uploads API (WP-23, F-J06, REQ-186, SCR-138 `/channels/uploads`). Reads need
costing.read; upload, commit and fee coverage costing.write (as the COGS import); undo also
needs users.manage (administrators). CSRF and the demo read-only guard come from
require_permission. Money leaves as {"amount": 4-dp string, "currency"}."""

from typing import Literal
from uuid import UUID

from app.ingestion.domain.uploads import MAX_BYTES
from app.ingestion.service import uploads as service
from app.platform.http.deps import database, require_permission, selected_workspace
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

READ = require_permission("costing.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
MANAGE = require_permission("users.manage", product="*", market="*")
ReportType = Literal["orders", "refunds", "fees", "settlements"]

router = APIRouter(prefix="/marketplace-uploads", tags=["ingestion"])


class UploadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["validate_only", "commit"]
    store_id: UUID
    report_type: ReportType
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_BYTES)
    account: str | None = Field(default=None, max_length=50)  # Amazon All Orders `Account` column


class CoverageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=8, max_length=1000)
    acknowledged: bool


def _ctx(request: Request, workspace, user) -> tuple:
    return database(request), workspace, user["id"], request.state.trace_id


@router.get("/templates/{report_type}")
async def upload_template(
    report_type: ReportType,
    request: Request,
    example: bool = Query(default=False),
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return service.template(report_type, example)


@router.get("")
async def uploads_overview(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await service.overview(database(request), workspace)


@router.get("/reconciliation")
async def settlement_reconciliation(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await service.reconciliation(database(request), workspace)


@router.post("")
async def upload_file(
    body: UploadBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await service.import_file(*_ctx(request, workspace, user), body.model_dump())


@router.post("/batches/{batch_id}/undo")
async def undo_upload_batch(
    batch_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
    admin=Depends(MANAGE),
):
    return await service.undo_batch(*_ctx(request, workspace, user), batch_id)


@router.post("/batches/{batch_id}/fee-coverage", status_code=201)
async def confirm_fee_coverage(
    batch_id: UUID,
    body: CoverageBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await service.confirm_fee_coverage(
        *_ctx(request, workspace, user), batch_id, body.note, body.acknowledged
    )
