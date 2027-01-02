# ruff: noqa: E501
"""Shared B2B helpers: database guard errors -> envelope codes, DC-10 document numbers, HSN rate
resolution for lines and document loading with revision checks (SQL in repo/documents.py)."""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from sqlalchemy.exc import DBAPIError, IntegrityError

from app.b2b.domain.documents import DOC_NO, internal_doc_no
from app.b2b.repo import documents
from app.b2b.repo import invoices as invoice_repo
from app.errors import AppError
from app.tax.domain.gst import VAT, resolve_rate, resolve_vat_rate
from app.tax.service import masters as tax
from app.workspace.service.periods import require_open

GUARD_CODES = {  # trigger message -> (status, code, message)
    "MAKER_CHECKER_VIOLATION": (403, "Approval must be done by someone other than the maker."),
    "B2B_DOC_IMMUTABLE": (409, "Posted documents cannot be changed; use a credit note."),
    "INVALID_STATE_TRANSITION": (409, "That status change is not allowed."),
    "CANCEL_REQUIRES_FULL_CREDIT_NOTE": (
        422,
        "A posted invoice is cancelled only by a posted full-value cancellation credit note.",
    ),
    "COMPLIANCE_REF_SET_ONCE": (409, "IRN and e-way bill references can be recorded only once."),
    "CN_EXCEEDS_INVOICE": (422, "Credit notes would exceed the invoice line."),
    "ALLOCATION_EXCEEDS_OUTSTANDING": (422, "The allocation is more than the invoice still owes."),
    "ALLOCATION_EXCEEDS_RECEIPT": (422, "Allocations are more than the receipt, TDS and charges."),
    "ALLOCATION_INVOICE_NOT_POSTED": (422, "Receipts are allocated only to posted invoices."),
}


@contextmanager
def guarded(conn):
    """Run statements in a savepoint; map the REQ-180 trigger errors to envelope codes."""
    try:
        with conn.begin_nested():
            yield
    except DBAPIError as exc:
        text_ = str(exc.orig)
        for code, (status, message) in GUARD_CODES.items():
            if code in text_:
                raise AppError(status, code, message) from exc
        raise


def require_open_period(conn, workspace, store_id, doc_date: date) -> None:
    """REQ-174 / spec §7.4 posting step 1: a document dated in a closed month of its store (the
    entity's B2B channel account, b2b.invoice.store_id) is not posted (422 PERIOD_CLOSED); re-date
    it into an open month or reopen the period first."""
    require_open(conn, workspace, store_id, doc_date, doc_date, "Posting this document")


def load(conn, workspace, table: str, doc_id, revision: int | None = None) -> dict:
    row = documents.lock(conn, workspace, table, doc_id)
    if row is None or row["deleted_at"] is not None:
        raise AppError(404, "NOT_FOUND", "Document was not found.")
    if revision is not None and row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "The document changed; reload and try again.")
    return dict(row)


def line_rates(conn, workspace, lines: list[dict], day: date, required: bool, supply: str, entity=None):
    """Approved rate valid on `day` per line: the HSN GST rate, or for a VAT document (CC-002) the
    entity's rate of the line's tax code. Missing -> None, or 422 when required. Returns
    (rate objects, their percentages); rate objects have `.id`."""
    if supply == VAT:
        rates = tax.vat_rates_of(conn, workspace, entity)
        out = []
        for ln in lines:
            rate = resolve_vat_rate(ln["tax_code"], day, rates)
            if rate is None and required:
                raise AppError(
                    422,
                    "VAT_RATE_MISSING",
                    f"No approved VAT rate for tax code {ln['tax_code']} on {day.isoformat()}; add it in Tax masters.",
                )
            out.append(rate)
        return out, [r.rate if r else None for r in out]
    rates = tax.rates(conn, workspace)
    out = []
    for ln in lines:
        rate = resolve_rate(ln["hsn"], day, rates)
        if rate is None and required:
            raise AppError(
                422,
                "HSN_RATE_MISSING",
                f"No approved GST rate for HSN {ln['hsn']} on {day.isoformat()}; add it in Tax masters.",
            )
        out.append(rate)
    return out, [r.gst_rate if r else None for r in out]


def attach_number(conn, workspace, entity, fy: str, doc_type: str, doc_id, doc_no: str | None):
    """DC-10: attach the document number at posting; returns (doc_no, numbering_mode)."""
    series = documents.lock_series(conn, workspace, entity, fy, doc_type)
    if series is None:
        raise AppError(
            422,
            "DOC_SERIES_MISSING",
            f"No {doc_type.replace('_', ' ')} number series for financial year {fy}; add one in Tax masters.",
        )
    if series["numbering_mode"] == "external":
        if not doc_no:
            raise AppError(
                422, "DOC_NO_REQUIRED", "Enter the number issued by your accounting system."
            )
        if not DOC_NO.fullmatch(doc_no):
            raise AppError(
                422, "DOC_NO_INVALID", "Use up to 16 letters, digits, '/' or '-' for the number."
            )
        if not documents.register(conn, workspace, entity, fy, doc_type, doc_id, doc_no):
            raise AppError(409, "DOC_NO_DUPLICATE", f"{doc_no} is already used in {fy}.")
        return doc_no, "external"
    if doc_no:
        raise AppError(422, "DOC_NO_NOT_ALLOWED", "This series numbers documents automatically.")
    n = series["next_no"]
    while True:  # skip numbers already taken by imported documents; gap-free otherwise
        candidate = internal_doc_no(series["prefix"], series["pad_width"], n)
        n += 1
        if documents.register(conn, workspace, entity, fy, doc_type, doc_id, candidate):
            break
    documents.advance_series(conn, series["id"], n)
    return candidate, "internal"


B2B_REGIMES = ("GST_SELLER", "VAT_SELLER")


def b2b_regime(conn, entity) -> str:
    """The regime a B2B document follows. The b2b context knows the Indian GST path and the
    VAT_SELLER path only; the other canonical regimes (CONSUMPTION_TAX, SALES_TAX_MF, MF_VAT) are
    refused here (422 REGIME_MISMATCH) instead of each caller testing a different predicate."""
    regime = tax.entity_regime(conn, entity)
    if regime not in B2B_REGIMES:
        raise AppError(
            422,
            "REGIME_MISMATCH",
            f"B2B documents support GST_SELLER and VAT_SELLER entities; this entity is {regime}.",
        )
    return regime


def base_currency(conn, workspace, entity) -> str:
    """The currency an entity's receivables and reports are kept in: INR for a GST_SELLER entity
    (export documents convert at the document rate, CALC-099); a VAT_SELLER entity's B2B store
    currency (CC-002). Never a hard-coded currency elsewhere."""
    if b2b_regime(conn, entity) == "GST_SELLER":
        return "INR"
    store = invoice_repo.b2b_store(conn, workspace, entity)
    if store is None:
        raise AppError(
            422, "B2B_STORE_MISSING", "Add a B2B store for this entity in Account settings first."
        )
    return store["currency"]


def dec(v) -> Decimal:
    return Decimal(str(v))


def unique_violation(exc: IntegrityError) -> bool:
    return "ux_b2b_invoice_extref" in str(exc.orig)
