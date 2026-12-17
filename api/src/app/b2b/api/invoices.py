"""B2B invoices API (WP-31 slice 31a; SCR-123, REQ-106, REQ-107, REQ-180, REQ-182): drafts, the
maker != checker approve / post chain, duplicate acknowledge / override, cancellation and
compliance references recorded once. Nothing is sent to a GST, IRP or e-way bill portal."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.b2b.api.common import APPROVE, READ, WRITE
from app.b2b.api.schemas import InvoiceBody, InvoiceUpdate, PostBody, ReasonBody, RefsBody, Revision
from app.b2b.service import credit_notes, invoices, workflow
from app.platform.http.deps import selected_workspace
from app.platform.http.records import run_read, run_write

router = APIRouter(prefix="/b2b", tags=["b2b"])


def _invoice(body: InvoiceBody) -> dict:
    data = body.model_dump()
    data["lines"] = [ln.model_dump() for ln in body.lines]
    return data


def _reason(data: dict) -> dict | None:
    """The discount reason the maker typed goes into the audit row (the service stores it only
    when a line discount is above the list maximum)."""
    reason = (data.get("discount_reason") or "").strip()
    return {"discount_reason": reason} if reason else None


@router.get("/invoices")
async def list_invoices(
    request: Request,
    status: Literal["", "draft", "approved", "posted", "cancelled"] = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await run_read(
        request,
        workspace,
        lambda c: {
            "items": invoices.list_invoices(c, workspace, status),
            "credit_notes": credit_notes.list_notes(c, workspace),
            "user_id": user["id"],
        },
    )


@router.get("/invoices/{invoice_id}")
async def get_invoice(
    invoice_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await run_read(request, workspace, lambda c: invoices.detail(c, workspace, invoice_id))


@router.post("/invoices", status_code=201)
async def create_invoice(
    body: InvoiceBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = _invoice(body)
    return await run_write(
        request,
        workspace,
        user,
        lambda c: invoices.create_draft(c, workspace, user["id"], data),
        "b2b.invoice_drafted",
        "b2b_invoice",
        after=_reason(data),
    )


@router.put("/invoices/{invoice_id}")
async def update_invoice(
    invoice_id: UUID,
    body: InvoiceUpdate,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = _invoice(body)
    return await run_write(
        request,
        workspace,
        user,
        lambda c: invoices.update_draft(c, workspace, user["id"], invoice_id, data),
        "b2b.invoice_draft_updated",
        "b2b_invoice",
        entity_id=invoice_id,
        after=_reason(data),
    )


@router.delete("/invoices/{invoice_id}", status_code=204)
async def delete_invoice(
    invoice_id: UUID,
    revision: int,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await run_write(
        request,
        workspace,
        user,
        lambda c: invoices.delete_draft(c, workspace, invoice_id, revision),
        "b2b.invoice_draft_deleted",
        "b2b_invoice",
        entity_id=invoice_id,
    )


@router.post("/invoices/{invoice_id}/approve")
async def approve(
    invoice_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.approve(c, workspace, user["id"], invoice_id, body.revision),
        "b2b.invoice_approved",
        "b2b_invoice",
        entity_id=invoice_id,
    )


@router.post("/invoices/{invoice_id}/acknowledge")
async def acknowledge(
    invoice_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.acknowledge(c, workspace, user["id"], invoice_id, body.revision),
        "b2b.invoice_dedup_acknowledged",
        "b2b_invoice",
        entity_id=invoice_id,
    )


@router.post("/invoices/{invoice_id}/reopen")
async def reopen(
    invoice_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.reopen(c, workspace, user["id"], invoice_id, body.revision),
        "b2b.invoice_reopened",
        "b2b_invoice",
        entity_id=invoice_id,
    )


@router.post("/invoices/{invoice_id}/post")
async def post(
    invoice_id: UUID,
    body: PostBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.post(c, workspace, user["id"], invoice_id, body.revision, body.doc_no),
        "b2b.invoice_posted",
        "b2b_invoice",
        entity_id=invoice_id,
    )


@router.post("/invoices/{invoice_id}/dedup-override")
async def override(
    invoice_id: UUID,
    body: ReasonBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.override(
            c, workspace, user["id"], invoice_id, body.revision, body.reason
        ),
        "b2b.invoice_dedup_overridden",
        "b2b_invoice",
        entity_id=invoice_id,
        after={"reason": body.reason},
    )


@router.post("/invoices/{invoice_id}/cancel")
async def cancel(
    invoice_id: UUID,
    body: ReasonBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.cancel(
            c, workspace, user["id"], invoice_id, body.revision, body.reason, body.credit_note_id
        ),
        "b2b.invoice_cancelled",
        "b2b_invoice",
        entity_id=invoice_id,
        after={"reason": body.reason},
    )


@router.post("/invoices/{invoice_id}/compliance-refs")
async def compliance_refs(
    invoice_id: UUID,
    body: RefsBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    refs = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: workflow.compliance_refs(c, workspace, invoice_id, body.revision, refs),
        "b2b.invoice_refs_recorded",
        "b2b_invoice",
        entity_id=invoice_id,
    )
