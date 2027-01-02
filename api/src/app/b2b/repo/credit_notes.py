# ruff: noqa: E501
"""b2b.credit_note and b2b.credit_note_line: drafts against one posted invoice, approve / post
updates and the list. The invoice-line bound is also a DB trigger (CN_EXCEEDS_INVOICE)."""

from sqlalchemy import text


def invoice_lines(conn, invoice_id) -> dict:
    """Invoice lines keyed by id (str) with what approved or posted notes already credit."""
    return {
        str(r["id"]): dict(r)
        for r in conn.execute(
            text("""
            SELECT l.id, l.variant_id, l.hsn, l.tax_code, l.qty, l.taxable, l.gst_rate, l.warehouse_id,
              l.cgst, l.sgst, l.igst, l.vat,
              COALESCE(c.qty, 0) AS credited_qty, COALESCE(c.taxable, 0) AS credited_taxable,
              COALESCE(c.cgst, 0) AS credited_cgst, COALESCE(c.sgst, 0) AS credited_sgst,
              COALESCE(c.igst, 0) AS credited_igst, COALESCE(c.vat, 0) AS credited_vat
            FROM b2b.invoice_line l
            LEFT JOIN LATERAL (
              SELECT sum(cl.qty) AS qty, sum(cl.taxable) AS taxable, sum(cl.cgst) AS cgst, sum(cl.sgst) AS sgst,
                     sum(cl.igst) AS igst, sum(cl.vat) AS vat
              FROM b2b.credit_note_line cl JOIN b2b.credit_note n ON n.id = cl.credit_note_id
              WHERE cl.linked_invoice_line_id = l.id AND n.status IN ('approved','posted')) c ON true
            WHERE l.invoice_id = :id"""),
            {"id": invoice_id},
        ).mappings()
    }


def insert(conn, params: dict):
    """params: ws, e, st, c, inv, d, r, rn, g, cur, tx, cg, sg, ig, vt, gt, dl, u."""
    return conn.execute(
        text("""
        INSERT INTO b2b.credit_note (workspace_id, legal_entity_id, store_id, customer_id,
          linked_invoice_id, doc_date, fy, reason, reason_note, gst_adjusted, currency, taxable_total,
          cgst_total, sgst_total, igst_total, vat_total, grand_total, gst_deadline, maker_id)
        VALUES (:ws, :e, :st, :c, :inv, :d, tax.india_fy(:d), :r, :rn, :g, :cur, :tx, :cg, :sg, :ig,
          :vt, :gt, :dl, :u) RETURNING id"""),
        params,
    ).scalar_one()


def insert_line(conn, params: dict) -> None:
    """params: ws, cn, n, li, v, hsn, tc, q, tx, rate, c, s, i, vat, cur, wh, rc."""
    conn.execute(
        text("""
        INSERT INTO b2b.credit_note_line (workspace_id, credit_note_id, line_no,
          linked_invoice_line_id, variant_id, hsn, tax_code, qty, taxable, gst_rate, cgst, sgst, igst,
          vat, currency, warehouse_id, return_condition)
        VALUES (:ws, :cn, :n, :li, :v, :hsn, :tc, :q, :tx, :rate, :c, :s, :i, :vat, :cur, :wh, :rc)"""),
        params,
    )


def approve(conn, workspace, note_id, user_id) -> None:
    conn.execute(
        text("""UPDATE b2b.credit_note SET status = 'approved', checker_id = :u, approved_at = now(),
                updated_at = now(), revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"u": user_id, "id": note_id, "ws": workspace},
    )


def post(conn, workspace, note_id, user_id, doc_no: str, mode: str) -> None:
    conn.execute(
        text("""UPDATE b2b.credit_note SET status = 'posted', doc_no = :no, numbering_mode = :m,
                posted_at = now(), posted_by = :u, updated_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"no": doc_no, "m": mode, "u": user_id, "id": note_id, "ws": workspace},
    )


def list_notes(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT n.id, n.doc_no, n.doc_date, n.status, n.reason, n.gst_adjusted, n.taxable_total,
                   n.cgst_total, n.sgst_total, n.igst_total, n.vat_total, n.grand_total, n.currency, n.revision,
                   n.maker_id, n.checker_id, n.linked_invoice_id, i.doc_no AS invoice_no,
                   c.legal_name AS customer, n.gst_deadline, n.legal_entity_id
            FROM b2b.credit_note n JOIN b2b.invoice i ON i.id = n.linked_invoice_id
            JOIN b2b.customer c ON c.id = n.customer_id
            WHERE n.workspace_id = :ws AND n.deleted_at IS NULL ORDER BY n.created_at DESC LIMIT 500"""),
            {"ws": workspace},
        ).mappings()
    ]
