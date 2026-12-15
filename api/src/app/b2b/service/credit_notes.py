# ruff: noqa: E501
"""B2B credit notes (WP-31; F-M03, CALC-095, REQ-108): always against one posted invoice,
same maker != checker chain, bounded by the invoice line (422 CN_EXCEEDS_INVOICE, also a DB
trigger), GST reversed on the invoice's heads unless it is a commercial (non-GST) note."""

from sqlalchemy import text

from app.b2b.service.common import attach_number, dec, guarded, load
from app.b2b.service.stock import restock
from app.errors import AppError
from app.tax.domain.gst import ZERO, cn_deadline, gst_split, quantise


def _invoice_lines(conn, invoice_id) -> dict:
    return {
        str(r["id"]): dict(r)
        for r in conn.execute(
            text("""
            SELECT l.id, l.variant_id, l.hsn, l.qty, l.taxable, l.gst_rate, l.warehouse_id,
              COALESCE((SELECT sum(cl.qty) FROM b2b.credit_note_line cl JOIN b2b.credit_note n
                ON n.id = cl.credit_note_id WHERE cl.linked_invoice_line_id = l.id
                AND n.status IN ('approved','posted')), 0) AS credited_qty,
              COALESCE((SELECT sum(cl.taxable) FROM b2b.credit_note_line cl JOIN b2b.credit_note n
                ON n.id = cl.credit_note_id WHERE cl.linked_invoice_line_id = l.id
                AND n.status IN ('approved','posted')), 0) AS credited_taxable
            FROM b2b.invoice_line l WHERE l.invoice_id = :id"""),
            {"id": invoice_id},
        ).mappings()
    }


def create(conn, workspace, user_id, body: dict) -> dict:
    inv = load(conn, workspace, "invoice", body["invoice_id"])
    if inv["status"] != "posted":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Credit notes need a posted invoice.")
    if body["doc_date"] < inv["doc_date"]:
        raise AppError(422, "VALIDATION_ERROR", "A credit note cannot be dated before its invoice.")
    known = _invoice_lines(conn, inv["id"])
    full = body["reason"] == "invoice_cancellation"
    wanted = (
        [{"invoice_line_id": k, "qty": v["qty"], "taxable": v["taxable"]} for k, v in known.items()]
        if full
        else body["lines"]
    )
    if not wanted:
        raise AppError(422, "LINES_REQUIRED", "Add at least one line.")
    gst = body.get("gst_adjusted", True) or full
    out, totals = [], {"tx": ZERO, "c": ZERO, "s": ZERO, "i": ZERO}
    for raw in wanted:
        line = known.get(str(raw["invoice_line_id"]))
        if line is None:
            raise AppError(422, "VALIDATION_ERROR", "A line does not belong to this invoice.")
        qty = dec(raw.get("qty") or 0)
        taxable = (
            quantise(dec(raw["taxable"]))
            if raw.get("taxable") is not None
            else quantise(line["taxable"] * qty / line["qty"])
        )
        if (
            qty + line["credited_qty"] > line["qty"]
            or taxable + line["credited_taxable"] > line["taxable"]
        ):
            raise AppError(422, "CN_EXCEEDS_INVOICE", "Credit notes would exceed the invoice line.")
        c, s, i = (
            (quantise(x) for x in gst_split(taxable, line["gst_rate"], inv["supply_type"]))
            if gst
            else (ZERO,) * 3
        )
        out.append((line, qty, taxable, c, s, i))
        totals = {
            "tx": totals["tx"] + taxable,
            "c": totals["c"] + c,
            "s": totals["s"] + s,
            "i": totals["i"] + i,
        }
    if full:  # freight sits on the invoice header, so its reversal does too
        totals = {
            "tx": totals["tx"] + inv["freight_taxable"],
            "c": totals["c"] + inv["freight_cgst"],
            "s": totals["s"] + inv["freight_sgst"],
            "i": totals["i"] + inv["freight_igst"],
        }
    grand = totals["tx"] + totals["c"] + totals["s"] + totals["i"]
    note_id = conn.execute(
        text("""
        INSERT INTO b2b.credit_note (workspace_id, legal_entity_id, store_id, customer_id,
          linked_invoice_id, doc_date, fy, reason, reason_note, gst_adjusted, currency, taxable_total,
          cgst_total, sgst_total, igst_total, grand_total, gst_deadline, maker_id)
        VALUES (:ws, :e, :st, :c, :inv, :d, tax.india_fy(:d), :r, :rn, :g, :cur, :tx, :cg, :sg, :ig,
          :gt, :dl, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": inv["legal_entity_id"],
            "st": inv["store_id"],
            "c": inv["customer_id"],
            "inv": inv["id"],
            "d": body["doc_date"],
            "r": body["reason"],
            "rn": body.get("reason_note"),
            "g": gst,
            "cur": inv["currency"],
            "tx": totals["tx"],
            "cg": totals["c"],
            "sg": totals["s"],
            "ig": totals["i"],
            "gt": grand,
            "dl": cn_deadline(inv["doc_date"]),
            "u": user_id,
        },
    ).scalar_one()
    for n, (line, qty, taxable, c, s, i) in enumerate(out, start=1):
        conn.execute(
            text("""
            INSERT INTO b2b.credit_note_line (workspace_id, credit_note_id, line_no,
              linked_invoice_line_id, variant_id, hsn, qty, taxable, gst_rate, cgst, sgst, igst,
              currency, warehouse_id, return_condition)
            VALUES (:ws, :cn, :n, :li, :v, :hsn, :q, :tx, :rate, :c, :s, :i, :cur, :wh, :rc)"""),
            {
                "ws": workspace,
                "cn": note_id,
                "n": n,
                "li": line["id"],
                "v": line["variant_id"],
                "hsn": line["hsn"],
                "q": qty,
                "tx": taxable,
                "rate": line["gst_rate"],
                "c": c,
                "s": s,
                "i": i,
                "cur": inv["currency"],
                "wh": line["warehouse_id"],
                "rc": "NA" if qty == 0 else "SELLABLE" if body.get("restock") else "UNSELLABLE",
            },
        )
    return {"id": note_id, "revision": 1, "grand_total": grand}


def approve(conn, workspace, user_id, note_id, revision: int) -> dict:
    note = load(conn, workspace, "credit_note", note_id, revision)
    if note["maker_id"] == user_id:
        raise AppError(403, "MAKER_CHECKER_VIOLATION", "The maker of a document cannot approve it.")
    if note["status"] != "draft":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only drafts can be approved.")
    with guarded(conn):
        conn.execute(
            text("""UPDATE b2b.credit_note SET status = 'approved', checker_id = :u, approved_at = now(),
                    updated_at = now(), revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
            {"u": user_id, "id": note_id, "ws": workspace},
        )
    return {"id": note_id, "revision": revision + 1}


def post(conn, workspace, user_id, note_id, revision: int, doc_no: str | None) -> dict:
    note = load(conn, workspace, "credit_note", note_id, revision)
    if note["maker_id"] == user_id:
        raise AppError(403, "MAKER_CHECKER_VIOLATION", "The maker of a document cannot post it.")
    if note["status"] != "approved":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only approved credit notes can be posted.")
    number, mode = attach_number(
        conn, workspace, note["legal_entity_id"], note["fy"], "credit_note", note_id, doc_no
    )
    with guarded(conn):
        conn.execute(
            text("""UPDATE b2b.credit_note SET status = 'posted', doc_no = :no, numbering_mode = :m,
                    posted_at = now(), posted_by = :u, updated_at = now(), revision = revision + 1
                    WHERE id = :id AND workspace_id = :ws"""),
            {"no": number, "m": mode, "u": user_id, "id": note_id, "ws": workspace},
        )
    stock = restock(conn, workspace, user_id, note, number)
    return {"id": note_id, "revision": revision + 1, "doc_no": number, "stock": stock}


def list_notes(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT n.id, n.doc_no, n.doc_date, n.status, n.reason, n.gst_adjusted, n.taxable_total,
                   n.cgst_total, n.sgst_total, n.igst_total, n.grand_total, n.currency, n.revision,
                   n.maker_id, n.checker_id, n.linked_invoice_id, i.doc_no AS invoice_no,
                   c.legal_name AS customer, n.gst_deadline
            FROM b2b.credit_note n JOIN b2b.invoice i ON i.id = n.linked_invoice_id
            JOIN b2b.customer c ON c.id = n.customer_id
            WHERE n.workspace_id = :ws AND n.deleted_at IS NULL ORDER BY n.created_at DESC LIMIT 500"""),
            {"ws": workspace},
        ).mappings()
    ]
