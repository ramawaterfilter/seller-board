"""Targets & budget vs actual API (WP-36, F-B15, REQ-082, SCR-131; CALC-107, CALC-045).
profit.read reads; costing.write (finance) sets, imports, copies and locks targets (CSRF,
demo read-only, revisions, audit). Money: 4-dp strings with currency; counts: {"count": n}."""

from decimal import Decimal
from typing import Literal

from app.errors import AppError
from app.platform.audit import append_audit
from app.platform.http.deps import database, require_permission, selected_workspace
from app.profit.service import targets as svc
from fastapi import APIRouter, Depends, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(tags=["targets"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
Version = Literal["budget", "forecast", "stretch"]
Metric = Literal["sales", "net_profit", "ad_spend", "net_sales", "orders", "units"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetBody(Strict):
    scope_type: Literal["consolidated", "entity", "channel"]
    legal_entity_id: str | None = None
    channel_code: str | None = None
    metric_code: Metric
    period_key: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    version: Version = "budget"
    target_value: str = Field(max_length=24)
    revision: int | None = None


class ImportBody(Strict):
    content: str = Field(min_length=1, max_length=1_000_000)
    version: Version = "budget"
    validate_only: bool = True


class CopyBody(Strict):
    year: int = Field(ge=2000, le=2100)
    version: Version = "budget"
    uplift_pct: str = Field(default="0", pattern=r"^-?\d{1,3}(\.\d{1,6})?$")
    entity: str = ""
    channel: str = ""


class LockBody(Strict):
    year: int = Field(ge=2000, le=2100)
    version: Version = "budget"


async def _read(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return await session.run_sync(fn)


async def _write(request, workspace, user, fn, action, entity_id, after):
    async with database(request).transaction(workspace) as session:
        out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=action,
            trace_id=request.state.trace_id,
            entity_type="target",
            entity_id=entity_id,
            after=jsonable_encoder(after),
        )
    return out


@router.get("/targets")
async def get_targets(
    request: Request,
    year: int | None = Query(default=None, ge=2000, le=2100),
    version: Version = "budget",
    entity: str = "",
    channel: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await _read(
        request,
        workspace,
        lambda c: svc.grid(c, workspace, user["id"], year, version, entity, channel),
    )


@router.get("/targets/progress")
async def get_progress(
    request: Request,
    period: Literal["mtd"] = "mtd",
    version: Version = "budget",
    entity: str = "",
    channel: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await _read(
        request,
        workspace,
        lambda c: svc.progress(c, workspace, user["id"], version, entity, channel),
    )


@router.put("/targets")
async def put_target(
    body: TargetBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.put(c, workspace, user["id"], data),
        "target.set",
        f"{body.metric_code}:{body.period_key}:{body.version}",
        data,
    )


@router.post("/targets/import")
async def import_targets(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    def go(c):
        return svc.import_csv(
            c, workspace, user["id"], body.content, body.version, body.validate_only
        )

    if body.validate_only:  # writes nothing, so no audit row
        return await _read(request, workspace, go)
    return await _write(
        request, workspace, user, go, "target.imported", body.version, {"version": body.version}
    )


@router.post("/targets/copy-last-year")
async def copy_last_year(
    body: CopyBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    uplift = Decimal(body.uplift_pct)
    if uplift <= -1:
        raise AppError(422, "VALIDATION_ERROR", "Uplift must be greater than -100 %.")
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.copy_last_year(
            c, workspace, user["id"], body.year, body.version, uplift, body.entity, body.channel
        ),
        "target.copied_last_year",
        f"{body.year}:{body.version}",
        body.model_dump(),
    )


@router.post("/targets/lock")
async def lock_version(
    body: LockBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.lock(c, workspace, user["id"], body.year, body.version),
        "target.version_locked",
        f"{body.year}:{body.version}",
        body.model_dump(),
    )
