# ruff: noqa: E501
"""Shared B2B helpers: database guard errors -> envelope codes, DC-10 document numbers, HSN rate
resolution for lines and document loading with revision checks."""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.b2b.domain.documents import DOC_NO, internal_doc_no
from app.errors import AppError
from app.tax.domain.gst import resolve_rate
from app.tax.service import masters as tax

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


def load(conn, workspace, table: str, doc_id, revision: int | None = None) -> dict:
    row = (
        conn.execute(
            text(f"SELECT * FROM b2b.{table} WHERE id = :id AND workspace_id = :ws FOR UPDATE"),
            {"id": doc_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if row is None or row["deleted_at"] is not None:
        raise AppError(404, "NOT_FOUND", "Document was not found.")
    if revision is not None and row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "The document changed; reload and try again.")
    return dict(row)


def line_rates(conn, workspace, hsns: list[str], day: date, required: bool):
    """Approved HSN rate valid on `day` per line; missing -> None, or 422 when required."""
    rates = tax.rates(conn, workspace)
    out = []
    for hsn in hsns:
        rate = resolve_rate(hsn, day, rates)
        if rate is None and required:
            raise AppError(
                422,
                "HSN_RATE_MISSING",
                f"No approved GST rate for HSN {hsn} on {day.isoformat()}; add it in Tax masters.",
            )
        out.append(rate)
    return out


def attach_number(conn, workspace, entity, fy: str, doc_type: str, doc_id, doc_no: str | None):
    """DC-10: attach the document number at posting; returns (doc_no, numbering_mode)."""
    series = (
        conn.execute(
            text("""SELECT * FROM b2b.doc_series WHERE workspace_id = :ws AND legal_entity_id = :e
                    AND fy = :fy AND doc_type = :t FOR UPDATE"""),
            {"ws": workspace, "e": entity, "fy": fy, "t": doc_type},
        )
        .mappings()
        .first()
    )
    if series is None:
        raise AppError(
            422,
            "DOC_SERIES_MISSING",
            f"No {doc_type.replace('_', ' ')} number series for financial year {fy}; add one in Tax masters.",
        )
    params = {"ws": workspace, "e": entity, "fy": fy, "t": doc_type, "id": doc_id}
    insert = text("""INSERT INTO b2b.doc_number_registry (workspace_id, legal_entity_id, fy, doc_no,
                     doc_type, doc_id) VALUES (:ws, :e, :fy, :no, :t, :id)
                     ON CONFLICT DO NOTHING RETURNING doc_no""")
    if series["numbering_mode"] == "external":
        if not doc_no:
            raise AppError(
                422, "DOC_NO_REQUIRED", "Enter the number issued by your accounting system."
            )
        if not DOC_NO.fullmatch(doc_no):
            raise AppError(
                422, "DOC_NO_INVALID", "Use up to 16 letters, digits, '/' or '-' for the number."
            )
        if conn.execute(insert, params | {"no": doc_no}).first() is None:
            raise AppError(409, "DOC_NO_DUPLICATE", f"{doc_no} is already used in {fy}.")
        return doc_no, "external"
    if doc_no:
        raise AppError(422, "DOC_NO_NOT_ALLOWED", "This series numbers documents automatically.")
    n = series["next_no"]
    while True:  # skip numbers already taken by imported documents; gap-free otherwise
        candidate = internal_doc_no(series["prefix"], series["pad_width"], n)
        n += 1
        if conn.execute(insert, params | {"no": candidate}).first() is not None:
            break
    conn.execute(
        text("UPDATE b2b.doc_series SET next_no = :n, revision = revision + 1 WHERE id = :id"),
        {"n": n, "id": series["id"]},
    )
    return candidate, "internal"


def dec(v) -> Decimal:
    return Decimal(str(v))


def unique_violation(exc: IntegrityError) -> bool:
    return "ux_b2b_invoice_extref" in str(exc.orig)
