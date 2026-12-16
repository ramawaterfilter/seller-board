"""B2B credit notes API (WP-31 slice 31a; SCR-124, REQ-108): drafted against one posted invoice,
approved and posted by someone other than the maker."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.b2b.api.common import APPROVE, WRITE
from app.b2b.api.schemas import CreditNoteBody, PostBody, Revision
from app.b2b.service import credit_notes
from app.platform.http.deps import selected_workspace
from app.platform.http.records import run_write

router = APIRouter(prefix="/b2b", tags=["b2b"])


@router.post("/credit-notes", status_code=201)
async def create_note(
    body: CreditNoteBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    data["lines"] = [ln.model_dump() for ln in body.lines]
    return await run_write(
        request,
        workspace,
        user,
        lambda c: credit_notes.create(c, workspace, user["id"], data),
        "b2b.credit_note_drafted",
        "b2b_credit_note",
        after={"invoice": data["invoice_id"], "reason": data["reason"]},
    )


@router.post("/credit-notes/{note_id}/approve")
async def approve_note(
    note_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: credit_notes.approve(c, workspace, user["id"], note_id, body.revision),
        "b2b.credit_note_approved",
        "b2b_credit_note",
        entity_id=note_id,
    )


@router.post("/credit-notes/{note_id}/post")
async def post_note(
    note_id: UUID,
    body: PostBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: credit_notes.post(c, workspace, user["id"], note_id, body.revision, body.doc_no),
        "b2b.credit_note_posted",
        "b2b_credit_note",
        entity_id=note_id,
    )
