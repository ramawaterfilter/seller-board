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
from app.ingestion.connectors.courier import parse as courier
from app.ingestion.service import courier as service
from app.platform.audit import append_audit
from app.platform.http.deps import database, require_permission, selected_workspace
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

router = APIRouter(prefix="/courier", tags=["courier"])
READ = require_permission("costing.read", product="*", market="*")
WRITE = require_permission("logistics.write", product="*", market="*")
CHARGE_COLUMNS = (
    "c.id, c.store_id, c.provider_code, c.invoice_no, c.invoice_date, c.awb, c.order_ref, "
    "c.forward_charge, c.return_charge, c.cod_charge, c.rto_charge, c.other_charge, "
    "c.gst_on_charges, c.currency, c.shipment_status, c.match_status, c.match_method, "
    "c.matched_order_id, h.external_order_id AS matched_order, i.footing_status, c.revision"
)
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


class ImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store_id: UUID
    provider_code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,29}$")  # synthetic codes, e.g. 3pl_a
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=courier.MAX_BYTES)


@router.post("/imports", status_code=201, dependencies=[Depends(enabled)])
async def import_file(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    async with database(request).transaction(workspace) as session:
        store = (
            (
                await session.execute(
                    text("""
            SELECT id, currency FROM ws.store WHERE id = :id AND workspace_id = :ws"""),
                    {"id": body.store_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if store is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        try:
            result = await service.import_file(
                session,
                workspace,
                dict(store),
                body.provider_code,
                body.file_name,
                body.content,
                user["id"],
            )
        except service.ImportRejected as rejected:
            status = 409 if rejected.code == "FILE_ALREADY_IMPORTED" else 422
            raise AppError(status, rejected.code, rejected.message) from None
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="courier.file_imported",
            trace_id=request.state.trace_id,
            entity_type="courier_file",
            entity_id=str(result["file_id"]),
            after={
                "provider_code": body.provider_code,
                "file_name": body.file_name,
                "rows": result["rows"],
                "duplicates": result["duplicates"],
                "dropped_columns": result["dropped_columns"],
            },
        )
    return result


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
    statuses = (
        ["unmatched", "ambiguous"]
        if match_status == "open"
        else [match_status]
        if match_status
        else None
    )
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {CHARGE_COLUMNS} FROM ing.courier_charge c
            JOIN ing.courier_invoice i ON i.id = c.courier_invoice_id
            LEFT JOIN ledger.order_header h ON h.id = c.matched_order_id
            WHERE c.workspace_id = :ws AND (CAST(:statuses AS text[]) IS NULL
                                            OR c.match_status = ANY(CAST(:statuses AS text[])))
            ORDER BY c.invoice_date DESC, c.invoice_no, c.id LIMIT 500"""),
                    {"ws": workspace, "statuses": statuses},
                )
            )
            .mappings()
            .all()
        )
        summary = (
            (
                await session.execute(
                    text("""
            SELECT match_status, count(*) AS n FROM ing.courier_charge
            WHERE workspace_id = :ws GROUP BY match_status"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
        held = (
            (
                await session.execute(
                    text("""
            SELECT invoice_no, provider_code, invoice_date, variance, currency
            FROM ing.courier_invoice WHERE workspace_id = :ws AND footing_status = 'unbalanced'
            ORDER BY invoice_date DESC"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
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


class ChargePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    action: Literal["match", "dispute", "ignore", "reopen"]
    order_ref: str | None = Field(default=None, min_length=1, max_length=120)


@router.patch("/charges/{charge_id}", dependencies=[Depends(enabled)])
async def update_charge(
    charge_id: UUID,
    body: ChargePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Manual match by order reference (spec §3.8 step 5), dispute, ignore or reopen."""
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("""
            SELECT id, store_id, awb, provider_code, match_status, matched_order_id, revision
            FROM ing.courier_charge WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                    {"id": charge_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AppError(404, "NOT_FOUND", "Charge was not found.")
        if row["revision"] != body.revision:
            raise AppError(409, "REVISION_CONFLICT", "Charge changed. Refresh before trying again.")
        status, method, order = row["match_status"], None, row["matched_order_id"]
        if body.action == "match":
            ref = courier.normalise_ref(body.order_ref)
            if not ref:
                raise AppError(422, "VALIDATION_ERROR", "Give the order reference to match.")
            _, found = await service.candidates(session, workspace, row["store_id"], None, ref)
            if len(found) != 1:
                raise AppError(
                    422,
                    "VALIDATION_ERROR",
                    "That reference does not name exactly one order of this store.",
                )
            status, method, order = "manual", "manual", next(iter(found))
        elif body.action == "dispute":
            status = "disputed"
        elif body.action == "ignore":
            status, order = "ignored", None
        else:
            status, order = "unmatched", None
        updated = (
            await session.execute(
                text("""
            UPDATE ing.courier_charge SET match_status = :status,
              match_method = CASE WHEN :status = 'disputed' THEN match_method ELSE :method END,
              matched_order_id = CAST(:order AS uuid),
              matched_at = CASE WHEN CAST(:order AS uuid) IS NULL THEN NULL ELSE now() END,
              revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING id"""),
                {
                    "status": status,
                    "method": method,
                    "order": order,
                    "id": charge_id,
                    "ws": workspace,
                },
            )
        ).scalar_one()
        if body.action == "match":
            await service.remember_awb(
                session, workspace, row["store_id"], order, row["awb"], row["provider_code"]
            )
        if body.action == "reopen":
            await service.match_store(session, workspace, row["store_id"])
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=f"courier.charge_{body.action}",
            trace_id=request.state.trace_id,
            entity_type="courier_charge",
            entity_id=str(updated),
            before={"match_status": row["match_status"]},
            after={
                "match_status": status,
                "order_ref": body.order_ref if body.action == "match" else None,
            },
        )
        out = (
            (
                await session.execute(
                    text(f"""
            SELECT {CHARGE_COLUMNS} FROM ing.courier_charge c
            JOIN ing.courier_invoice i ON i.id = c.courier_invoice_id
            LEFT JOIN ledger.order_header h ON h.id = c.matched_order_id
            WHERE c.id = :id AND c.workspace_id = :ws"""),
                    {"id": charge_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
    return charge_out(out)


@router.get("/status")
async def status(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    """Lets the UI show or hide the courier section without a 404 probe."""
    return {"enabled": bool(request.app.state.settings.courier_actuals)}
