"""Tax masters API (WP-31; F-M08, SCR-128, REQ-113): HSN rates (maker proposes, a different
user approves), entity tax settings, LUT references, B2B document series and read-only
compliance flags. Records only: no IRN, e-way bill or GST return is generated or filed."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.b2b.service import masters as b2b_masters
from app.platform.http.deps import require_permission, selected_workspace
from app.platform.http.records import run_read, run_write
from app.tax.api.schemas import LutBody, RateBody, Revision, SeriesBody, SettingBody, VatRateBody
from app.tax.service import masters as svc

router = APIRouter(prefix="/tax", tags=["tax"])
READ = require_permission("b2b.read", product="*", market="*")
WRITE = require_permission("tax.master.write", product="*", market="*")
APPROVE = require_permission("tax.master.approve", product="*", market="*")


@router.get("/masters")
async def masters(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await run_read(
        request,
        workspace,
        lambda c: {
            "rates": svc.list_rates(c, workspace),
            "vat_rates": svc.list_vat_rates(c, workspace),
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
    return await run_write(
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
    return await run_write(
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
    return await run_write(
        request,
        workspace,
        user,
        lambda c: svc.approve_rate(c, workspace, user["id"], rate_id, body.revision),
        "tax.hsn_rate_approved",
        "hsn_rate",
    )


@router.post("/vat-rates", status_code=201)
async def propose_vat_rate(
    body: VatRateBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """CC-002: propose a VAT rate for an entity's tax code (a second person approves)."""
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: svc.propose_vat_rate(c, workspace, user["id"], data),
        "tax.vat_rate_proposed",
        "vat_rate",
        after=data,
    )


@router.post("/vat-rates/{rate_id}/approve")
async def approve_vat_rate(
    rate_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: svc.approve_vat_rate(c, workspace, user["id"], rate_id, body.revision),
        "tax.vat_rate_approved",
        "vat_rate",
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
    return await run_write(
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
    return await run_write(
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
    return await run_write(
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
    return await run_read(request, workspace, lambda c: {"items": svc.flags(c, workspace, as_of)})
