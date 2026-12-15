# ruff: noqa: E501
"""B2B invoice life-cycle (WP-31; spec §7.4, REQ-107, REQ-180, REQ-182): draft -> approved ->
posted, maker != checker, legal amounts quantised at approval and re-verified at posting,
duplicate checks at both steps, DC-10 numbering at posting, cancellation only through a posted
full-value credit note, compliance references recorded once. Nothing is sent anywhere."""

from sqlalchemy import text

from app.b2b.domain.receivables import add_months
from app.b2b.service.common import attach_number, guarded, load
from app.b2b.service.invoices import (
    TOTALS_SET,
    _totals,
    check_duplicates,
    totals_params,
    write_lines,
)
from app.b2b.service.stock import dispatch
from app.errors import AppError
from app.tax.service import masters as tax

LINE_KEYS = (
    "variant_id",
    "hsn",
    "qty",
    "list_price",
    "disc_pct",
    "warehouse_id",
    "foc",
    "description",
)


def _not_maker(inv: dict, user_id, action: str) -> None:
    if inv["maker_id"] == user_id:
        raise AppError(
            403, "MAKER_CHECKER_VIOLATION", f"The maker of a document cannot {action} it."
        )


def _stored_lines(conn, invoice_id) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text(
                f"SELECT {', '.join(LINE_KEYS)}, hsn_rate_id FROM b2b.invoice_line "
                "WHERE invoice_id = :id ORDER BY line_no"
            ),
            {"id": invoice_id},
        ).mappings()
    ]


def acknowledge(conn, workspace, user_id, invoice_id, revision: int) -> dict:
    """The maker confirms a possible-duplicate warning is a different sale."""
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    if inv["status"] != "draft":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only drafts are acknowledged.")
    status = check_duplicates(conn, workspace, inv)
    if status == "blocked":
        raise AppError(
            422, "B2B_DUPLICATE_OF_CHANNEL_ORDER", "The reference matches a channel order."
        )
    conn.execute(
        text("""UPDATE b2b.invoice SET dedup_status = :s, revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {
            "s": "acknowledged" if status == "warning" else "clear",
            "id": invoice_id,
            "ws": workspace,
        },
    )
    return {"id": invoice_id, "revision": revision + 1}


def override(conn, workspace, user_id, invoice_id, revision: int, reason: str) -> dict:
    """Checker-only: the B2B invoice is the source of truth for a blocked reference. The
    channel-order exclusion from the P&L lands with the B2B profit view (slice 31b)."""
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    _not_maker(inv, user_id, "override the duplicate check on")
    if inv["status"] != "draft" or check_duplicates(conn, workspace, inv) != "blocked":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only a blocked draft can be overridden.")
    conn.execute(
        text("""UPDATE b2b.invoice SET dedup_status = 'overridden', dedup_override_reason = :r,
                dedup_override_by = :u, revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"r": reason, "u": user_id, "id": invoice_id, "ws": workspace},
    )
    return {"id": invoice_id, "revision": revision + 1}


def approve(conn, workspace, user_id, invoice_id, revision: int) -> dict:
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    _not_maker(inv, user_id, "approve")
    if inv["status"] != "draft":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only drafts can be approved.")
    lines = _stored_lines(conn, invoice_id)
    rates, ins, totals = _totals(
        conn, workspace, inv["doc_date"], lines, inv, inv["supply_type"], True
    )
    lut = None
    if inv["supply_type"] in ("sez_lut", "export_lut"):
        lut = tax.valid_lut(conn, workspace, inv["legal_entity_id"], inv["doc_date"])
        if lut is None:
            raise AppError(422, "LUT_MISSING", "Record a LUT valid on the invoice date first.")
    due = None
    if inv["doc_type"] == "export_invoice":  # CALC-099 realisation deadline (⚠ FEMA months)
        months = conn.execute(
            text(
                "SELECT export_realisation_months FROM tax.entity_setting WHERE legal_entity_id = :e"
            ),
            {"e": inv["legal_entity_id"]},
        ).scalar_one_or_none()
        due = add_months(inv["doc_date"], months or 9)
    status = check_duplicates(conn, workspace, inv | {"grand_total": totals.grand_total})
    if status == "blocked" and inv["dedup_status"] != "overridden":
        _block(conn, workspace, invoice_id)
    if status == "warning" and inv["dedup_status"] not in ("acknowledged", "overridden"):
        raise AppError(
            422,
            "DEDUP_WARNING_UNACKNOWLEDGED",
            "A channel order with a similar amount and date exists; the maker must confirm it differs.",
        )
    keep = inv["dedup_status"] if inv["dedup_status"] in ("acknowledged", "overridden") else status
    with guarded(conn):
        write_lines(conn, workspace, invoice_id, lines, rates, ins, totals, inv["currency"])
        conn.execute(
            text(f"""UPDATE b2b.invoice SET {TOTALS_SET}, status = 'approved', checker_id = :u,
                     approved_at = now(), lut_id = :lut, realisation_due_date = :rdue, customer_snapshot = (SELECT jsonb_build_object('legal_name', legal_name, 'gstin', gstin,
                       'state_code', state_code, 'customer_code', customer_code) FROM b2b.customer WHERE id = :cust), dedup_status = :dd,
                     updated_at = now(), revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
            {
                "u": user_id,
                "lut": lut,
                "cust": inv["customer_id"],
                "rdue": due,
                "dd": keep,
                "id": invoice_id,
                "ws": workspace,
                **totals_params(totals),
            },
        )
    return {"id": invoice_id, "revision": revision + 1, "grand_total": totals.grand_total}


def _block(conn, workspace, invoice_id):
    """The request fails (and rolls back); the next check finds the same match again."""
    raise AppError(
        422,
        "B2B_DUPLICATE_OF_CHANNEL_ORDER",
        "This reference matches a Shopify draft order or Amazon Business order; a sale is never counted twice.",
    )


def reopen(conn, workspace, user_id, invoice_id, revision: int) -> dict:
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    if inv["status"] != "approved":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only approved invoices can be reopened.")
    with guarded(conn):
        conn.execute(
            text("""UPDATE b2b.invoice SET status = 'draft', updated_at = now(), revision = revision + 1
                    WHERE id = :id AND workspace_id = :ws"""),
            {"id": invoice_id, "ws": workspace},
        )
    return {"id": invoice_id, "revision": revision + 1}


def post(conn, workspace, user_id, invoice_id, revision: int, doc_no: str | None) -> dict:
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    _not_maker(inv, user_id, "post")
    if inv["status"] != "approved":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only approved invoices can be posted.")
    lines = _stored_lines(conn, invoice_id)
    rates, _, totals = _totals(
        conn, workspace, inv["doc_date"], lines, inv, inv["supply_type"], True
    )
    if any(str(r.id) != str(ln["hsn_rate_id"]) for r, ln in zip(rates, lines, strict=True)):
        raise AppError(
            409, "TAX_RATE_CHANGED", "A GST rate changed since approval; reopen and re-approve."
        )
    if totals.grand_total != inv["grand_total"] or totals.cgst_total != totals.sgst_total:
        raise AppError(409, "TAX_RATE_CHANGED", "Totals no longer match the approved document.")
    status = check_duplicates(conn, workspace, inv)
    if status == "blocked" and inv["dedup_status"] != "overridden":
        raise AppError(
            422, "B2B_DUPLICATE_OF_CHANNEL_ORDER", "The reference now matches a channel order."
        )
    number, mode = attach_number(
        conn, workspace, inv["legal_entity_id"], inv["fy"], inv["doc_type"], invoice_id, doc_no
    )
    with guarded(conn):
        conn.execute(
            text("""UPDATE b2b.invoice SET status = 'posted', doc_no = :no, numbering_mode = :m,
                    posted_at = now(), posted_by = :u, updated_at = now(), revision = revision + 1
                    WHERE id = :id AND workspace_id = :ws"""),
            {"no": number, "m": mode, "u": user_id, "id": invoice_id, "ws": workspace},
        )
    stock = dispatch(conn, workspace, user_id, inv, number)
    return {"id": invoice_id, "revision": revision + 1, "doc_no": number, "stock": stock}


def cancel(
    conn, workspace, user_id, invoice_id, revision: int, reason: str, credit_note_id=None
) -> dict:
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    if inv["status"] == "posted" and credit_note_id is None:
        raise AppError(
            422,
            "CANCEL_REQUIRES_FULL_CREDIT_NOTE",
            "Post a full-value cancellation credit note first, then cancel.",
        )
    with guarded(conn):
        conn.execute(
            text("""UPDATE b2b.invoice SET status = 'cancelled', cancelled_at = now(), cancelled_by = :u,
                    cancel_reason = :r, cancel_credit_note_id = :cn, updated_at = now(),
                    revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
            {"u": user_id, "r": reason, "cn": credit_note_id, "id": invoice_id, "ws": workspace},
        )
    return {"id": invoice_id, "revision": revision + 1}


def compliance_refs(conn, workspace, invoice_id, revision: int, refs: dict) -> dict:
    """Record IRN / e-way bill references obtained elsewhere (never generated here); set once."""
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    if inv["status"] != "posted":
        raise AppError(
            409, "INVALID_STATE_TRANSITION", "References are recorded on posted invoices."
        )
    keys = (
        "irn",
        "irn_ack_date",
        "ewb_no",
        "ewb_date",
        "shipping_bill_no",
        "shipping_bill_date",
        "port_code",
    )
    values = {k: refs.get(k) or inv[k] for k in keys}
    with guarded(conn):
        conn.execute(
            text("""UPDATE b2b.invoice SET irn = :irn, irn_ack_date = :irn_ack_date, ewb_no = :ewb_no,
                    ewb_date = :ewb_date, shipping_bill_no = :shipping_bill_no,
                    shipping_bill_date = :shipping_bill_date, port_code = :port_code, updated_at = now(), revision = revision + 1
                    WHERE id = :id AND workspace_id = :ws"""),
            {"id": invoice_id, "ws": workspace, **values},
        )
    return {"id": invoice_id, "revision": revision + 1}
