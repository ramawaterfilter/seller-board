# ruff: noqa: E501
"""B2B API (WP-31 slice 31a; SCR-122..124, SCR-126; REQ-106..109, REQ-180, REQ-182).
b2b.read reads, b2b.write makes drafts / customers / imports, b2b.approve approves and posts
(never the maker). Every write is CSRF-protected, demo read-only, revision-checked and audited.
Documents are recorded only: nothing is sent to a GST, IRP or e-way bill portal."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.b2b.service import (
    credit_notes,
    imports,
    invoices,
    masters,
    performance,
    receivables,
    workflow,
)
from app.platform.http.deps import database, require_permission, selected_workspace
from app.platform.http.records import AMOUNT, run_read, run_write
from app.workspace.service.rbac import permitted

router = APIRouter(prefix="/b2b", tags=["b2b"])
READ = require_permission("b2b.read", product="*", market="*")
WRITE = require_permission("b2b.write", product="*", market="*")
APPROVE = require_permission("b2b.approve", product="*", market="*")
CODE = r"^[A-Z0-9][A-Z0-9-]{0,19}$"
QTY = r"^\d{1,10}(\.\d{1,4})?$"
PCT = r"^(0(\.\d{1,6})?|1(\.0{1,6})?)$"
STATE = r"^[0-9]{2}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CustomerBody(Strict):
    legal_entity_id: UUID
    customer_code: str = Field(pattern=CODE)
    legal_name: str = Field(min_length=1, max_length=160)
    trade_name: str | None = Field(default=None, max_length=160)
    customer_type: Literal["distributor", "dealer", "institution", "intercompany"]
    counterparty_legal_entity_id: UUID | None = None
    gst_registration_type: Literal["regular", "composition", "unregistered", "sez", "overseas"] = (
        "regular"
    )
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    pan: str | None = Field(default=None, pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")
    state_code: str | None = Field(default=None, pattern=STATE)
    country: str = Field(default="IN", pattern=r"^[A-Z]{2}$")
    place_of_supply_default: str | None = Field(default=None, pattern=STATE)
    credit_terms_days: int = Field(default=30, ge=0, le=365)
    credit_limit: str | None = Field(default=None, pattern=AMOUNT)
    salesperson_id: UUID | None = None
    territory_id: UUID | None = None
    msme_registered: bool = False
    tds_194q_deductor: bool = False
    status: Literal["active", "on_hold", "archived"] = "active"


class CustomerPatch(CustomerBody):
    """Partial update: only the fields sent change (the selling entity never changes)."""

    revision: int
    legal_entity_id: UUID | None = None
    customer_code: str | None = Field(default=None, pattern=CODE)
    legal_name: str | None = Field(default=None, min_length=1, max_length=160)
    customer_type: Literal["distributor", "dealer", "institution", "intercompany"] | None = None


class NamedBody(Strict):
    legal_entity_id: UUID
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=1, max_length=80)
    territory_id: UUID | None = None


class LineBody(Strict):
    variant_id: UUID
    hsn: str = Field(pattern=r"^[0-9]{4}([0-9]{2}){0,2}$")
    qty: str = Field(pattern=QTY)
    list_price: str = Field(pattern=AMOUNT)
    disc_pct: str = Field(default="0", pattern=PCT)
    warehouse_id: UUID
    foc: bool = False
    description: str | None = Field(default=None, max_length=200)


class InvoiceBody(Strict):
    customer_id: UUID
    doc_date: date
    place_of_supply: str | None = Field(default=None, pattern=STATE)
    export_mode: Literal["sez_lut", "sez_igst", "export_lut", "export_igst"] | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    fx_rate: str | None = Field(default=None, pattern=r"^\d{1,10}(\.\d{1,10})?$")
    invoice_discount: str = Field(default="0", pattern=AMOUNT)
    freight_charged: str = Field(default="0", pattern=AMOUNT)
    freight_borne: str = Field(default="0", pattern=AMOUNT)
    external_ref_type: (
        Literal[
            "customer_po", "shopify_draft_order", "amazon_business_order", "legacy_invoice", "other"
        ]
        | None
    ) = None
    external_ref: str | None = Field(default=None, max_length=60, pattern=r"^[A-Za-z0-9/_. -]+$")
    notes: str | None = Field(default=None, max_length=500)
    lines: list[LineBody] = Field(min_length=1, max_length=200)


class InvoiceUpdate(InvoiceBody):
    revision: int


class Revision(Strict):
    revision: int


class PostBody(Strict):
    revision: int
    doc_no: str | None = Field(default=None, max_length=40)


class ReasonBody(Strict):
    revision: int
    reason: str = Field(min_length=3, max_length=300)
    credit_note_id: UUID | None = None


class RefsBody(Strict):
    revision: int
    irn: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    irn_ack_date: date | None = None
    ewb_no: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    ewb_date: date | None = None
    shipping_bill_no: str | None = Field(default=None, pattern=r"^[A-Za-z0-9/-]{1,20}$")
    shipping_bill_date: date | None = None
    port_code: str | None = Field(default=None, pattern=r"^[A-Z0-9]{3,10}$")


class CnLine(Strict):
    invoice_line_id: UUID
    qty: str = Field(default="0", pattern=QTY)
    taxable: str | None = Field(default=None, pattern=AMOUNT)


class CreditNoteBody(Strict):
    invoice_id: UUID
    doc_date: date
    reason: Literal[
        "sales_return",
        "price_adjustment",
        "post_sale_discount",
        "scheme_rebate",
        "deficiency",
        "invoice_cancellation",
        "other",
    ]
    reason_note: str | None = Field(default=None, max_length=300)
    gst_adjusted: bool = True
    restock: bool = False
    lines: list[CnLine] = Field(default_factory=list, max_length=200)


class ImportBody(Strict):
    mode: Literal["validate_only", "commit"]
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)


def _invoice(body: InvoiceBody) -> dict:
    data = body.model_dump()
    data["lines"] = [ln.model_dump() for ln in body.lines]
    return data


@router.get("/lookups")
async def lookups(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await run_read(
        request, workspace, lambda c: masters.lookups(c, workspace) | {"user_id": user["id"]}
    )


@router.get("/customers")
async def list_customers(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        unmasked = await permitted(session, user["id"], workspace, "tax.identifier.read", "*", "*")
    return await run_read(
        request,
        workspace,
        lambda c: {"items": masters.list_customers(c, workspace, unmasked), "unmasked": unmasked},
    )


@router.post("/customers", status_code=201)
async def create_customer(
    body: CustomerBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: masters.create_customer(c, workspace, user["id"], data["legal_entity_id"], data),
        "b2b.customer_created",
        "b2b_customer",
        after={"customer_code": data["customer_code"]},
    )


@router.patch("/customers/{customer_id}")
async def update_customer(
    customer_id: UUID,
    body: CustomerPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump(exclude_unset=True)
    data.pop("legal_entity_id", None)
    return await run_write(
        request,
        workspace,
        user,
        lambda c: masters.update_customer(c, workspace, customer_id, data),
        "b2b.customer_updated",
        "b2b_customer",
        entity_id=customer_id,
    )


@router.post("/territories", status_code=201)
async def create_territory(
    body: NamedBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: {"id": masters.create_territory(c, workspace, data)},
        "b2b.territory_created",
        "b2b_territory",
        after={"code": data["code"]},
    )


@router.post("/salespeople", status_code=201)
async def create_salesperson(
    body: NamedBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump() | {"display_name": body.name}
    return await run_write(
        request,
        workspace,
        user,
        lambda c: {"id": masters.create_salesperson(c, workspace, data)},
        "b2b.salesperson_created",
        "b2b_salesperson",
        after={"code": data["code"]},
    )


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


@router.post("/import")
async def run_import(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """validate_only writes nothing (not even audit); commit writes drafts only."""
    if body.mode == "validate_only":
        return await run_read(
            request,
            workspace,
            lambda c: imports.run(
                c, workspace, user["id"], body.file_name, body.content, body.mode
            ),
        )
    return await run_write(
        request,
        workspace,
        user,
        lambda c: imports.run(c, workspace, user["id"], body.file_name, body.content, body.mode),
        "b2b.import_committed",
        "import_batch",
        entity_id=workspace,
    )


@router.get("/import")
async def import_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await run_read(
        request,
        workspace,
        lambda c: {"items": imports.history(c, workspace), "template": imports.TEMPLATE},
    )


# --- slice 31b: collections (SCR-125), performance (SCR-127) ---------------------------------
class AllocationBody(Strict):
    invoice_id: UUID
    amount: str = Field(default="0", pattern=AMOUNT)
    tds: str = Field(default="0", pattern=AMOUNT)
    bank_charges: str = Field(default="0", pattern=AMOUNT)


class ReceiptBody(Strict):
    customer_id: UUID
    receipt_date: date
    mode: Literal["bank_transfer", "cheque", "upi", "card", "cash", "other"]
    bank_ref: str | None = Field(default=None, max_length=60)
    amount_received: str = Field(pattern=AMOUNT)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    fx_rate: str = Field(default="1", pattern=r"^\d{1,10}(\.\d{1,10})?$")
    tds_withheld: str = Field(default="0", pattern=AMOUNT)
    tds_section: str | None = Field(default=None, max_length=20)
    bank_charges: str = Field(default="0", pattern=AMOUNT)
    allocations: list[AllocationBody] = Field(default_factory=list, max_length=200)


class ReverseBody(Strict):
    reason: str = Field(min_length=3, max_length=300)


class PolicyBody(Strict):
    revision: int | None = None
    dso_window_days: int = Field(default=90, ge=1, le=730)
    ecl_matrix: dict[Literal["0-30", "31-45", "46-60", "61-90", ">90"], str]
    stock_deduction: bool = False


class RuleBody(Strict):
    legal_entity_id: UUID
    salesperson_id: UUID | None = None
    basis: Literal["invoiced", "collected"]
    rate: str = Field(pattern=PCT)
    valid_from: date
    valid_to: date | None = None


@router.get("/receivables")
async def receivables_view(
    request: Request,
    as_of: date | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await run_read(
        request,
        workspace,
        lambda c: receivables.aging(c, workspace, as_of)
        | {"receipts": receivables.list_receipts(c, workspace)},
    )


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
    import json
    from decimal import Decimal, InvalidOperation

    try:
        if any(not (0 <= Decimal(v) <= 1) for v in body.ecl_matrix.values()):
            raise InvalidOperation
    except InvalidOperation as exc:
        from app.errors import AppError

        raise AppError(
            422, "VALIDATION_ERROR", "Provision rates are fractions between 0 and 1."
        ) from exc
    data = body.model_dump() | {"ecl_matrix_json": json.dumps(body.ecl_matrix)}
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


@router.get("/performance")
async def performance_view(
    request: Request,
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    group: Literal["salesperson", "territory", "customer"] = "salesperson",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Defaults to the Indian financial year to date (India time), computed here, not in the browser."""
    from app.errors import AppError
    from app.profit.service.report import today_in

    today = today_in("Asia/Kolkata")
    end = end or today
    start = start or date(today.year if today.month >= 4 else today.year - 1, 4, 1)
    if end < start:
        raise AppError(422, "VALIDATION_ERROR", "The end date is before the start date.")
    return await run_read(
        request,
        workspace,
        lambda c: performance.performance(c, workspace, start, end, group)
        | {"rules": performance.list_rules(c, workspace)},
    )


@router.post("/commission-rules", status_code=201)
async def add_rule(
    body: RuleBody, request: Request, workspace=Depends(selected_workspace), user=Depends(APPROVE)
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: {"id": performance.add_rule(c, workspace, user["id"], data)},
        "b2b.commission_rule_added",
        "commission_rule",
        after=data,
    )
