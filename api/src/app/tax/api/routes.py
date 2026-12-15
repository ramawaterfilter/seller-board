"""Tax masters API (WP-31; F-M08, SCR-128, REQ-113): HSN rates (maker proposes, a different
user approves), entity tax settings, LUT references, B2B document series and read-only
compliance flags. Records only: no IRN, e-way bill or GST return is generated or filed."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from app.b2b.service import masters as b2b_masters
from app.platform.audit import append_audit
from app.tax.service import masters as svc
from app.workspace.api.deps import database, require_permission, selected_workspace

router = APIRouter(prefix="/tax", tags=["tax"])
READ = require_permission("b2b.read", product="*", market="*")
WRITE = require_permission("tax.master.write", product="*", market="*")
APPROVE = require_permission("tax.master.approve", product="*", market="*")
RATE = r"^(0(\.\d{1,6})?|1(\.0{1,6})?)$"
AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"
Q4 = Decimal("0.0001")


def wire(value):
    """Decimals leave as strings (never JSON numbers); 4 dp except rates keep 6."""
    if isinstance(value, Decimal):
        exp = value.as_tuple().exponent
        q = Decimal("0.000001") if isinstance(exp, int) and exp == -6 else Q4
        return format(value.quantize(q, rounding=ROUND_HALF_EVEN), "f")
    if isinstance(value, dict):
        return {k: wire(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [wire(v) for v in value]
    return value


async def _write(request, workspace, user, fn, action, entity_type, entity_id=None, after=None):
    async with database(request).transaction(workspace) as session:
        out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=action,
            trace_id=request.state.trace_id,
            entity_type=entity_type,
            entity_id=str(entity_id or (out or {}).get("id") or ""),
            after=jsonable_encoder(wire(after)) if after else None,
        )
    return wire(out)


async def _read(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return wire(await session.run_sync(fn))


class RateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hsn_code: str = Field(pattern=r"^[0-9]{4}([0-9]{2}){0,2}$")
    description: str | None = Field(default=None, max_length=200)
    gst_rate: str = Field(pattern=RATE)
    effective_from: date
    effective_to: date | None = None
    source_note: str = Field(min_length=1, max_length=300)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


class SettingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int | None = None
    state_code: str | None = Field(default=None, pattern=r"^[0-9]{2}$")
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    aato_cr: str | None = Field(default=None, pattern=r"^\d{1,8}(\.\d{1,4})?$")
    udyam_registered: bool | None = None
    irn_required_aato_cr: str | None = Field(default=None, pattern=r"^\d{1,8}(\.\d{1,4})?$")
    irn_late_aato_cr: str | None = Field(default=None, pattern=r"^\d{1,8}(\.\d{1,4})?$")
    irn_report_days: int | None = Field(default=None, ge=1, le=365)
    ewb_threshold: str | None = Field(default=None, pattern=AMOUNT)
    tds_194q_rate: str | None = Field(default=None, pattern=RATE)
    tds_threshold: str | None = Field(default=None, pattern=AMOUNT)
    msme_payment_days: int | None = Field(default=None, ge=1, le=365)
    export_realisation_months: int | None = Field(default=None, ge=1, le=36)


class LutBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legal_entity_id: UUID
    lut_ref: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9/._-]+$")
    valid_from: date
    valid_to: date


class SeriesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legal_entity_id: UUID
    fy: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    doc_type: Literal["invoice", "credit_note"]
    prefix: str = Field(default="", max_length=15, pattern=r"^[A-Za-z0-9/-]*$")
    pad_width: int = Field(default=5, ge=1, le=10)
    numbering_mode: Literal["external", "internal"] = "external"


@router.get("/masters")
async def masters(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await _read(
        request,
        workspace,
        lambda c: {
            "rates": svc.list_rates(c, workspace),
            "settings": svc.entity_settings(c, workspace),
            "luts": svc.list_luts(c, workspace),
            "series": b2b_masters.lookups(c, workspace)["series"],
            "user_id": user["id"],
        },
    )


@router.post("/hsn-rates", status_code=201)
async def propose_rate(
    body: RateBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.propose_rate(c, workspace, user["id"], data),
        "tax.hsn_rate_proposed",
        "hsn_rate",
        after=data,
    )


@router.post("/hsn-rates/seed", status_code=201)
async def seed_rates(request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)):
    """Load the UNVERIFIED seed rates as pending proposals (a second person approves)."""
    return await _write(
        request,
        workspace,
        user,
        lambda c: {"proposed": svc.load_seed(c, workspace, user["id"])},
        "tax.hsn_rate_seed_loaded",
        "workspace",
        entity_id=workspace,
    )


@router.post("/hsn-rates/{rate_id}/approve")
async def approve_rate(
    rate_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.approve_rate(c, workspace, user["id"], rate_id, body.revision),
        "tax.hsn_rate_approved",
        "hsn_rate",
    )


@router.put("/entity-settings/{entity_id}")
async def put_setting(
    entity_id: UUID,
    body: SettingBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.put_entity_setting(c, workspace, user["id"], entity_id, data),
        "tax.entity_setting_updated",
        "legal_entity",
        entity_id=entity_id,
        after={k: v for k, v in data.items() if k != "gstin"},
    )


@router.post("/lut", status_code=201)
async def add_lut(
    body: LutBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await _write(
        request,
        workspace,
        user,
        lambda c: svc.add_lut(c, workspace, user["id"], data),
        "tax.lut_recorded",
        "lut",
        after=data,
    )


@router.post("/doc-series", status_code=201)
async def add_series(
    body: SeriesBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await _write(
        request,
        workspace,
        user,
        lambda c: {"id": b2b_masters.create_series(c, workspace, user["id"], data)},
        "b2b.doc_series_created",
        "doc_series",
        after=data,
    )


@router.get("/compliance-flags")
async def compliance_flags(
    request: Request,
    as_of: date | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """CALC-102 reminders for posted invoices (read only; nothing generated)."""
    return await _read(request, workspace, lambda c: {"items": svc.flags(c, workspace, as_of)})
