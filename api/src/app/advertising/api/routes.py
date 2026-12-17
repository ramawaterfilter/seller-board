"""Manual ad spend API (WP-37, REQ-117; spend only, marketing omitted v0.3). Reads need
costing.read, writes costing.write (the Expenses screen's grants; CSRF and demo read-only are
enforced by require_permission). Money arrives and leaves as 4-dp strings."""

from typing import Literal
from uuid import UUID

from app.advertising.service import manual as service
from app.platform.http.deps import database, require_permission, selected_workspace
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

READ = require_permission("costing.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"  # NUMERIC(18,4), non-negative

router = APIRouter(prefix="/ad-spend", tags=["advertising"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccountBody(Strict):
    name: str = Field(min_length=1, max_length=80)
    platform: Literal["google_ads", "meta_ads", "amazon_ads", "tiktok_ads", "csv_other"]
    store_id: UUID
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")


class AccountPatch(Strict):
    status: Literal["active", "paused"]
    revision: int


class MonthBody(Strict):
    amount: str = Field(pattern=AMOUNT)


class AdSpendImport(Strict):
    mode: Literal["validate_only", "commit"]
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)


def _ctx(request: Request, workspace, user) -> tuple:
    return database(request), workspace, user["id"], request.state.trace_id


@router.get("/accounts")
async def accounts(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await service.list_accounts(database(request), workspace)


@router.post("/accounts", status_code=201)
async def create_account(
    body: AccountBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await service.create_account(*_ctx(request, workspace, user), body.model_dump())


@router.patch("/accounts/{account_id}")
async def patch_account(
    account_id: UUID,
    body: AccountPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await service.set_status(
        *_ctx(request, workspace, user), account_id, body.status, body.revision
    )


@router.get("/months")
async def months(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await service.list_months(database(request), workspace)


@router.put("/accounts/{account_id}/months/{month}")
async def put_month(
    account_id: UUID,
    month: str,
    body: MonthBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await service.put_month(*_ctx(request, workspace, user), account_id, month, body.amount)


@router.delete("/accounts/{account_id}/months/{month}")
async def delete_month(
    account_id: UUID,
    month: str,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await service.delete_month(*_ctx(request, workspace, user), account_id, month)


@router.post("/import")
async def run_import(
    body: AdSpendImport,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await service.import_file(
        *_ctx(request, workspace, user), body.file_name, body.content, body.mode
    )
