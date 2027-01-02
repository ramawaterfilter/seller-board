# ruff: noqa: E501
"""B2B credit notes (WP-31; F-M03, CALC-095, REQ-108): always against one posted invoice,
same maker != checker chain, bounded by the invoice line (422 CN_EXCEEDS_INVOICE, also a DB
trigger), GST reversed on the invoice's heads unless it is a commercial (non-GST) note.
SQL in repo/credit_notes.py."""

from app.b2b.repo import credit_notes as repo
from app.b2b.service.common import attach_number, dec, guarded, load, require_open_period
from app.b2b.service.stock import restock
from app.errors import AppError
from app.tax.domain.gst import ZERO, cn_deadline, quantise, tax_split


def create(conn, workspace, user_id, body: dict) -> dict:
    inv = load(conn, workspace, "invoice", body["invoice_id"])
    if inv["status"] != "posted":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Credit notes need a posted invoice.")
    if body["doc_date"] < inv["doc_date"]:
        raise AppError(400, "VALIDATION_ERROR", "A credit note cannot be dated before its invoice.")
    known = repo.invoice_lines(conn, inv["id"])
    full = body["reason"] == "invoice_cancellation"
    wanted = (
        [{"invoice_line_id": k, "qty": v["qty"], "taxable": v["taxable"]} for k, v in known.items()]
        if full
        else body["lines"]
    )
    if not wanted:
        raise AppError(422, "LINES_REQUIRED", "Add at least one line.")
    gst = body.get("gst_adjusted", True) or full
    out, totals = [], {"tx": ZERO, "c": ZERO, "s": ZERO, "i": ZERO, "v": ZERO}
    for raw in wanted:
        line = known.get(str(raw["invoice_line_id"]))
        if line is None:
            raise AppError(400, "VALIDATION_ERROR", "A line does not belong to this invoice.")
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
        # gst_rate holds the line's rate for both regimes (CC-002: the VAT rate on a 'vat' document)
        c, s, i, v = (
            (quantise(x) for x in tax_split(taxable, line["gst_rate"], inv["supply_type"]))
            if gst
            else (ZERO,) * 4
        )
        if gst:
            # Per-note rounding never credits more tax than the invoice line still carries, and the
            # note that credits the last of the taxable takes exactly the rest (no 0.01 left over).
            left = {k: line[k] - line[f"credited_{k}"] for k in ("cgst", "sgst", "igst", "vat")}
            if taxable + line["credited_taxable"] == line["taxable"]:
                c, s, i, v = left["cgst"], left["sgst"], left["igst"], left["vat"]
            else:
                c, s, i, v = (min(x, left[k]) for x, k in zip((c, s, i, v), ("cgst", "sgst", "igst", "vat"), strict=True))
        out.append((line, qty, taxable, c, s, i, v))
        totals = {
            "tx": totals["tx"] + taxable,
            "c": totals["c"] + c,
            "s": totals["s"] + s,
            "i": totals["i"] + i,
            "v": totals["v"] + v,
        }
    if full:  # freight sits on the invoice header, so its reversal does too
        totals = {
            "tx": totals["tx"] + inv["freight_taxable"],
            "c": totals["c"] + inv["freight_cgst"],
            "s": totals["s"] + inv["freight_sgst"],
            "i": totals["i"] + inv["freight_igst"],
            "v": totals["v"] + inv["freight_vat"],
        }
    grand = totals["tx"] + totals["c"] + totals["s"] + totals["i"] + totals["v"]
    note_id = repo.insert(
        conn,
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
            "vt": totals["v"],
            "gt": grand,
            "dl": cn_deadline(inv["doc_date"]),
            "u": user_id,
        },
    )
    for n, (line, qty, taxable, c, s, i, v) in enumerate(out, start=1):
        repo.insert_line(
            conn,
            {
                "ws": workspace,
                "cn": note_id,
                "n": n,
                "li": line["id"],
                "v": line["variant_id"],
                "hsn": line["hsn"],
                "tc": line["tax_code"],
                "q": qty,
                "tx": taxable,
                "rate": line["gst_rate"],
                "c": c,
                "s": s,
                "i": i,
                "vat": v,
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
        repo.approve(conn, workspace, note_id, user_id)
    return {"id": note_id, "revision": revision + 1}


def post(conn, workspace, user_id, note_id, revision: int, doc_no: str | None) -> dict:
    note = load(conn, workspace, "credit_note", note_id, revision)
    # Spec §7.4: maker or checker may post, only after a different person approved it.
    if note["status"] != "approved":
        raise AppError(409, "INVALID_STATE_TRANSITION", "Only approved credit notes can be posted.")
    require_open_period(conn, workspace, note["store_id"], note["doc_date"])
    number, mode = attach_number(
        conn, workspace, note["legal_entity_id"], note["fy"], "credit_note", note_id, doc_no
    )
    with guarded(conn):
        repo.post(conn, workspace, note_id, user_id, number, mode)
    stock = restock(conn, workspace, user_id, note, number)
    return {"id": note_id, "revision": revision + 1, "doc_no": number, "stock": stock}


def list_notes(conn, workspace) -> list[dict]:
    return repo.list_notes(conn, workspace)
