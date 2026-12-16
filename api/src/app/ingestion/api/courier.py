"""CON-32 courier / 3PL actual charges (F-D16 CONDITIONAL, WP-35; spec §3.8, contract CON-32).

Gated by RCI_COURIER_ACTUALS (default off): while off every route answers 404, as if the
feature did not exist. Files are uploaded as text in JSON (no multipart dependency);
imports and manual matches need logistics.write, reads costing.read. Every change is
audited. Read only: nothing here writes to a courier or 3PL.
"""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.errors import AppError
from app.ingestion.api.schemas import ChargePatch, ImportBody
from app.ingestion.service import courier as service
from app.platform.http.deps import database, require_permission, selected_workspace
from fastapi import APIRouter, Depends, Request

router = APIRouter(prefix="/courier", tags=["courier"])
READ = require_permission("costing.read", product="*", market="*")
WRITE = require_permission("logistics.write", product="*", market="*")
COMPONENTS = (
    "forward_charge",
    "return_charge",
    "cod_charge",
    "rto_charge",
    "other_charge",
    "gst_on_charges",
)


def enabled(request: Request) -> None:
    if not request.app.state.settings.courier_actuals:
        raise AppError(404, "NOT_FOUND", "Resource was not found.")


def _money(value, currency):
    return {"amount": format(value.quantize(Decimal("0.0001")), "f"), "currency": currency}


def charge_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "provider_code",
            "invoice_no",
            "invoice_date",
            "awb",
            "order_ref",
            "shipment_status",
            "match_status",
            "match_method",
            "matched_order_id",
            "matched_order",
            "footing_status",
            "revision",
        )
    }
    out.update({k: _money(row[k], row["currency"]) for k in COMPONENTS})
    return out


@router.post("/imports", status_code=201, dependencies=[Depends(enabled)])
async def import_file(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await service.upload(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.store_id,
        body.provider_code,
        body.file_name,
        body.content,
    )


@router.get("/charges", dependencies=[Depends(enabled)])
async def list_charges(
    request: Request,
    match_status: Literal[
        "matched", "unmatched", "ambiguous", "manual", "disputed", "ignored", "open", ""
    ] = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Latest 500 rows; `open` = unmatched + ambiguous (the work queue)."""
    rows, summary, held = await service.charges(database(request), workspace, match_status)
    return {
        "items": [charge_out(r) for r in rows],
        "summary": {r["match_status"]: r["n"] for r in summary},
        "held_invoices": [
            {
                **{k: h[k] for k in ("invoice_no", "provider_code", "invoice_date")},
                "variance": _money(h["variance"], h["currency"]),
            }
            for h in held
        ],
    }


@router.patch("/charges/{charge_id}", dependencies=[Depends(enabled)])
async def update_charge(
    charge_id: UUID,
    body: ChargePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Manual match by order reference (spec §3.8 step 5), dispute, ignore or reopen."""
    row = await service.review(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        charge_id,
        body.revision,
        body.action,
        body.order_ref,
    )
    return charge_out(row)


@router.get("/status")
async def status(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    """Lets the UI show or hide the courier section without a 404 probe."""
    return {"enabled": bool(request.app.state.settings.courier_actuals)}
