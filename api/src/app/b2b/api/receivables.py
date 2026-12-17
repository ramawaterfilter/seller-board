"""B2B collections API (WP-31 slice 31b; SCR-125): aging, receipts (append-only; reversal is a
new row), TDS certificates per customer x FY quarter (F-M05: TDS EXPECTED until recorded,
MISMATCH when the certificate amount differs) and the per-entity receivables policy."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.b2b.api.common import APPROVE, READ, WRITE
from app.b2b.api.schemas import PolicyBody, ReceiptBody, ReverseBody, TdsCertificateBody
from app.b2b.service import receivables
from app.platform.http.deps import selected_workspace
from app.platform.http.records import run_read, run_write

router = APIRouter(prefix="/b2b", tags=["b2b"])


@router.get("/receivables")
async def receivables_view(
    request: Request,
    as_of: date | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    def view(c):
        quarters = receivables.tds_quarters(c, workspace)
        return receivables.aging(c, workspace, as_of) | {
            "receipts": receivables.list_receipts(c, workspace, quarters),
            "tds_quarters": quarters,
        }

    return await run_read(request, workspace, view)


@router.post("/receipts", status_code=201)
async def record_receipt(
    body: ReceiptBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    data["allocations"] = [a.model_dump() for a in body.allocations]
    return await run_write(
        request,
        workspace,
        user,
        lambda c: receivables.record_receipt(c, workspace, user["id"], data),
        "b2b.receipt_recorded",
        "b2b_receipt",
        after={"amount": data["amount_received"], "currency": data["currency"]},
    )


@router.post("/receipts/{receipt_id}/reverse", status_code=201)
async def reverse_receipt(
    receipt_id: UUID,
    body: ReverseBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    return await run_write(
        request,
        workspace,
        user,
        lambda c: receivables.reverse_receipt(c, workspace, user["id"], receipt_id, body.reason),
        "b2b.receipt_reversed",
        "b2b_receipt",
        entity_id=receipt_id,
        after={"reason": body.reason},
    )


@router.post("/tds-certificates", status_code=201)
async def record_tds_certificate(
    body: TdsCertificateBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: receivables.record_quarter_certificate(c, workspace, user["id"], data),
        "b2b.tds_certificate_recorded",
        "b2b_customer",
        entity_id=data["customer_id"],
        after={k: data[k] for k in ("fy", "quarter", "certificate_no", "amount")},
    )


@router.get("/policy")
async def get_policy(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await run_read(request, workspace, lambda c: {"items": receivables.policy(c, workspace)})


@router.put("/policy/{entity_id}")
async def put_policy(
    entity_id: UUID,
    body: PolicyBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(APPROVE),
):
    data = body.model_dump() | {"ecl_matrix_json": receivables.ecl_matrix_json(body.ecl_matrix)}
    return await run_write(
        request,
        workspace,
        user,
        lambda c: receivables.put_policy(c, workspace, user["id"], entity_id, data),
        "b2b.policy_updated",
        "legal_entity",
        entity_id=entity_id,
        after={"stock_deduction": body.stock_deduction},
    )
