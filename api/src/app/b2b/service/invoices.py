# ruff: noqa: E501
"""B2B invoice drafts, reads and the duplicate check (WP-31; F-M02, CALC-093/094/100).
Drafts keep exact amounts and may lack a rate (shown as missing); approval resolves rates,
quantises the legal amounts and checks duplicates (workflow.py)."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.b2b.domain.documents import LineIn, compute, normalise_ref, window_match
from app.b2b.service.common import dec, guarded, line_rates, load, unique_violation
from app.errors import AppError
from app.tax.domain.gst import supply_type

ZERO = Decimal(0)
SEZ = {"sez_lut", "sez_igst"}
EXPORT = {"export_lut", "export_igst"}


def _customer(conn, workspace, customer_id) -> dict:
    row = (
        conn.execute(
            text("SELECT * FROM b2b.customer WHERE id = :id AND workspace_id = :ws"),
            {"id": customer_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    if row["status"] != "active":
        raise AppError(422, "CUSTOMER_INACTIVE", "This customer is on hold or archived.")
    return dict(row)


def _context(conn, workspace, customer: dict, body: dict) -> dict:
    """Seller store, supplier state, place of supply and supply type for a document."""
    entity = customer["legal_entity_id"]
    store = conn.execute(
        text("""SELECT id FROM ws.store WHERE workspace_id = :ws AND legal_entity_id = :e
                AND channel = 'b2b' AND active ORDER BY created_at LIMIT 1"""),
        {"ws": workspace, "e": entity},
    ).scalar_one_or_none()
    if store is None:
        raise AppError(
            422, "B2B_STORE_MISSING", "Add a B2B store for this entity in Account settings first."
        )
    state = conn.execute(
        text("SELECT state_code FROM tax.entity_setting WHERE legal_entity_id = :e"), {"e": entity}
    ).scalar_one_or_none()
    if state is None:
        raise AppError(
            422, "SUPPLIER_STATE_MISSING", "Set the entity's GST state in Tax masters first."
        )
    export_mode = body.get("export_mode")
    if export_mode not in (None, *SEZ, *EXPORT):
        raise AppError(422, "VALIDATION_ERROR", "Unknown supply type.")
    if export_mode in EXPORT:  # CALC-099: foreign currency at the document rate, no place of supply
        currency = body.get("currency") or customer["currency"]
        rate = (
            dec(body["fx_rate"])
            if body.get("fx_rate")
            else (Decimal(1) if currency == "INR" else None)
        )
        if rate is None or rate <= 0:
            raise AppError(422, "FX_RATE_REQUIRED", "Enter the rate to INR on the invoice date.")
        pos, doc_type = None, "export_invoice"
    else:
        currency, rate, doc_type = "INR", Decimal(1), "invoice"
        pos = (
            body.get("place_of_supply")
            or customer["place_of_supply_default"]
            or customer["state_code"]
        )
        if pos is None:
            raise AppError(422, "PLACE_OF_SUPPLY_REQUIRED", "Choose the place of supply.")
    supply = supply_type(state, pos, export_mode)
    return {
        "legal_entity_id": entity,
        "store_id": store,
        "supplier_state_code": state,
        "place_of_supply": pos,
        "supply_type": supply,
        "doc_type": doc_type,
        "currency": currency,
        "fx_rate": rate,
        "lut_mode": supply in ("sez_lut", "export_lut"),
    }


def _lines(conn, workspace, raw: list[dict]) -> list[dict]:
    if not raw:
        raise AppError(422, "LINES_REQUIRED", "Add at least one line.")
    if len(raw) > 200:
        raise AppError(422, "VALIDATION_ERROR", "At most 200 lines per document.")
    known = conn.execute(
        text("""SELECT (SELECT array_agg(id::text) FROM cost.product_variant WHERE workspace_id = :ws),
                       (SELECT array_agg(id::text) FROM inv.warehouse WHERE workspace_id = :ws)"""),
        {"ws": workspace},
    ).one()
    variants, warehouses = set(known[0] or []), set(known[1] or [])
    for ln in raw:
        if str(ln["variant_id"]) not in variants or str(ln["warehouse_id"]) not in warehouses:
            raise AppError(422, "VALIDATION_ERROR", "Unknown product or warehouse on a line.")
    return raw


def _totals(conn, workspace, doc_date, lines: list[dict], body: dict, supply: str, required: bool):
    rates = line_rates(conn, workspace, [ln["hsn"] for ln in lines], doc_date, required)
    ins = [
        LineIn(
            dec(ln["qty"]),
            dec(ln["list_price"]),
            dec(ln.get("disc_pct") or 0),
            r.gst_rate if r else ZERO,
            bool(ln.get("foc")),
        )
        for ln, r in zip(lines, rates, strict=True)
    ]
    try:
        totals = compute(
            ins,
            dec(body.get("invoice_discount") or 0),
            dec(body.get("freight_charged") or 0),
            supply,
            posting=required,
        )
    except ValueError as exc:
        raise AppError(422, "DISCOUNT_EXCEEDS_VALUE", str(exc)) from exc
    return rates, ins, totals


def write_lines(
    conn, workspace, invoice_id, lines, rates, ins, totals, currency: str = "INR"
) -> None:
    conn.execute(
        text("DELETE FROM b2b.invoice_line WHERE invoice_id = :id AND workspace_id = :ws"),
        {"id": invoice_id, "ws": workspace},
    )
    for n, (ln, r, i, o) in enumerate(zip(lines, rates, ins, totals.lines, strict=True), start=1):
        conn.execute(
            text("""
            INSERT INTO b2b.invoice_line (workspace_id, invoice_id, line_no, variant_id, description,
              hsn, qty, list_price, disc_pct, invoice_discount_alloc, taxable, hsn_rate_id, gst_rate,
              cgst, sgst, igst, currency, warehouse_id, foc)
            VALUES (:ws, :inv, :n, :v, :d, :hsn, :qty, :lp, :disc, :alloc, :tx, :rid, :rate,
              :c, :s, :i, :cur, :wh, :foc)"""),
            {
                "ws": workspace,
                "inv": invoice_id,
                "n": n,
                "v": ln["variant_id"],
                "d": ln.get("description"),
                "hsn": ln["hsn"],
                "qty": i.qty,
                "lp": i.list_price,
                "disc": i.disc_pct,
                "alloc": o.alloc,
                "tx": o.taxable,
                "rid": r.id if r else None,
                "rate": i.rate,
                "c": o.cgst,
                "s": o.sgst,
                "i": o.igst,
                "cur": currency,
                "wh": ln["warehouse_id"],
                "foc": i.foc,
            },
        )


def totals_params(totals) -> dict:
    return {
        "ft": totals.freight_taxable,
        "fr": totals.freight_rate,
        "fc": totals.freight_tax[0],
        "fs": totals.freight_tax[1],
        "fi": totals.freight_tax[2],
        "tt": totals.taxable_total,
        "ct": totals.cgst_total,
        "st": totals.sgst_total,
        "it": totals.igst_total,
        "gt": totals.grand_total,
    }


TOTALS_SET = """freight_taxable = :ft, freight_gst_rate = :fr, freight_cgst = :fc, freight_sgst = :fs,
  freight_igst = :fi, taxable_total = :tt, cgst_total = :ct, sgst_total = :st, igst_total = :it,
  grand_total = :gt"""


def create_draft(conn, workspace, user_id, body: dict, source: str = "manual", batch=None) -> dict:
    customer = _customer(conn, workspace, body["customer_id"])
    ctx = _context(conn, workspace, customer, body)
    lines = _lines(conn, workspace, body["lines"])
    rates, ins, totals = _totals(
        conn, workspace, body["doc_date"], lines, body, ctx["supply_type"], False
    )
    ref = normalise_ref(body.get("external_ref"))
    params = {
        "ws": workspace,
        "cust": customer["id"],
        "u": user_id,
        "d": body["doc_date"],
        "terms": customer["credit_terms_days"],
        "due": body["doc_date"] + timedelta(days=customer["credit_terms_days"]),
        "disc": dec(body.get("invoice_discount") or 0),
        "fc_in": dec(body.get("freight_charged") or 0),
        "fb": dec(body.get("freight_borne") or 0),
        "ic": customer["counterparty_legal_entity_id"],
        "is_ic": customer["counterparty_legal_entity_id"] is not None,
        "rt": body.get("external_ref_type") if ref else None,
        "ref": ref,
        "src": source,
        "batch": batch,
        "sp": customer["salesperson_id"],
        "ter": customer["territory_id"],
        "notes": body.get("notes"),
        **ctx,
        **totals_params(totals),
    }
    try:
        with conn.begin_nested():
            invoice_id = conn.execute(
                text("""
                INSERT INTO b2b.invoice (workspace_id, legal_entity_id, store_id, customer_id, doc_date,
                  fy, doc_type, fx_rate, supply_type, supplier_state_code, place_of_supply, export_lut, currency,
                  salesperson_id, territory_id, credit_terms_days, due_date, invoice_discount,
                  freight_charged, freight_borne, is_intercompany, counterparty_legal_entity_id,
                  external_ref_type, external_ref, source, import_batch_id, maker_id, notes)
                VALUES (:ws, :legal_entity_id, :store_id, :cust, :d, tax.india_fy(:d), :doc_type, :fx_rate, :supply_type,
                  :supplier_state_code, :place_of_supply, :lut_mode, :currency, :sp, :ter,
                  :terms, :due, :disc, :fc_in, :fb, :is_ic, :ic, :rt, :ref, :src, :batch, :u,
                  :notes)
                RETURNING id"""),
                params,
            ).scalar_one()
            conn.execute(
                text(f"UPDATE b2b.invoice SET {TOTALS_SET} WHERE id = :id"),
                {"id": invoice_id, **totals_params(totals)},
            )
            write_lines(conn, workspace, invoice_id, lines, rates, ins, totals, ctx["currency"])
    except IntegrityError as exc:
        if unique_violation(exc):
            raise AppError(
                409, "B2B_DUPLICATE_REF", f"Another live invoice already uses reference {ref}."
            ) from exc
        raise
    return {"id": invoice_id, "revision": 1}


def update_draft(conn, workspace, user_id, invoice_id, body: dict) -> dict:
    inv = load(conn, workspace, "invoice", invoice_id, body["revision"])
    if inv["status"] != "draft":
        raise AppError(409, "B2B_DOC_IMMUTABLE", "Only drafts can be edited; reopen it first.")
    customer = _customer(conn, workspace, body["customer_id"])
    ctx = _context(conn, workspace, customer, body)
    lines = _lines(conn, workspace, body["lines"])
    rates, ins, totals = _totals(
        conn, workspace, body["doc_date"], lines, body, ctx["supply_type"], False
    )
    ref = normalise_ref(body.get("external_ref"))
    try:
        with guarded(conn):
            write_lines(conn, workspace, invoice_id, lines, rates, ins, totals, ctx["currency"])
            conn.execute(
                text(f"""
                UPDATE b2b.invoice SET customer_id = :cust, doc_date = :d, supply_type = :supply_type,
                  place_of_supply = :place_of_supply, export_lut = :lut_mode, doc_type = :doc_type,
                  currency = :currency, fx_rate = :fx_rate,
                  credit_terms_days = :terms, due_date = :due, invoice_discount = :disc,
                  freight_charged = :fc_in, freight_borne = :fb, is_intercompany = :is_ic,
                  counterparty_legal_entity_id = :ic, external_ref_type = :rt, external_ref = :ref,
                  salesperson_id = :sp, territory_id = :ter, notes = :notes,
                  dedup_status = 'unchecked', {TOTALS_SET}, updated_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
                {
                    "id": invoice_id,
                    "ws": workspace,
                    "cust": customer["id"],
                    "d": body["doc_date"],
                    "terms": customer["credit_terms_days"],
                    "due": body["doc_date"] + timedelta(days=customer["credit_terms_days"]),
                    "disc": dec(body.get("invoice_discount") or 0),
                    "fc_in": dec(body.get("freight_charged") or 0),
                    "fb": dec(body.get("freight_borne") or 0),
                    "ic": customer["counterparty_legal_entity_id"],
                    "is_ic": customer["counterparty_legal_entity_id"] is not None,
                    "rt": body.get("external_ref_type") if ref else None,
                    "ref": ref,
                    "sp": customer["salesperson_id"],
                    "ter": customer["territory_id"],
                    "notes": body.get("notes"),
                    **ctx,
                    **totals_params(totals),
                },
            )
    except IntegrityError as exc:
        if unique_violation(exc):
            raise AppError(
                409, "B2B_DUPLICATE_REF", f"Another live invoice uses reference {ref}."
            ) from exc
        raise
    return {"id": invoice_id, "revision": inv["revision"] + 1}


def delete_draft(conn, workspace, invoice_id, revision: int) -> None:
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    if inv["status"] != "draft":
        raise AppError(409, "B2B_DOC_IMMUTABLE", "Only drafts can be deleted.")
    conn.execute(
        text("""UPDATE b2b.invoice SET deleted_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"id": invoice_id, "ws": workspace},
    )


def check_duplicates(conn, workspace, inv: dict) -> str:
    """CALC-100 at approval and posting: exact reference -> blocked; amount within 1.00 and
    date within 3 days -> warning (the maker acknowledges). Checks are recorded."""
    rows = conn.execute(
        text("""
        SELECT id, external_reference, order_total, (order_ts AT TIME ZONE 'UTC')::date AS day,
               CASE WHEN channel = 'shopify' THEN 'shopify_draft_order' ELSE 'amazon_business_order' END AS src
        FROM ledger.order_header
        WHERE workspace_id = :ws AND legal_entity_id = :e
          AND ((channel = 'shopify' AND sales_channel_detail = 'draft_orders')
               OR (channel = 'amazon' AND is_business_order))
          AND (upper(regexp_replace(external_reference, '\\s', '', 'g')) = :ref
               OR order_ts BETWEEN CAST(:lo AS date) AND CAST(:hi AS date))"""),
        {
            "ws": workspace,
            "e": inv["legal_entity_id"],
            "ref": inv["external_ref"] or "",
            "lo": inv["doc_date"] - timedelta(days=4),
            "hi": inv["doc_date"] + timedelta(days=4),
        },
    ).mappings()
    status = "clear"
    for r in rows:
        exact = (
            inv["external_ref"] and normalise_ref(r["external_reference"]) == inv["external_ref"]
        )
        near = r["order_total"] is not None and window_match(
            inv["grand_total"], inv["doc_date"], r["order_total"], r["day"]
        )
        if not (exact or near):
            continue
        outcome = "blocked" if exact else "warning"
        conn.execute(
            text("""INSERT INTO b2b.dedup_check (workspace_id, invoice_id, candidate_source,
                    candidate_ref, rule, outcome) VALUES (:ws, :inv, :src, :ref, :rule, :out)"""),
            {
                "ws": workspace,
                "inv": inv["id"],
                "src": r["src"],
                "ref": r["id"],
                "rule": "external_ref_exact" if exact else "amount_date_window",
                "out": outcome,
            },
        )
        status = "blocked" if exact or status == "blocked" else "warning"
    return status


def list_invoices(conn, workspace, status: str = "") -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT i.id, i.doc_no, i.doc_date, i.status, i.supply_type, i.place_of_supply,
                   i.taxable_total, i.cgst_total, i.sgst_total, i.igst_total, i.grand_total, i.currency,
                   i.dedup_status, i.external_ref, i.revision, i.source, c.legal_name AS customer,
                   c.customer_code, m.display_name AS maker, k.display_name AS checker,
                   i.maker_id, i.checker_id, e.name AS entity
            FROM b2b.invoice i JOIN b2b.customer c ON c.id = i.customer_id
            JOIN ws.legal_entity e ON e.id = i.legal_entity_id
            LEFT JOIN ws."user" m ON m.id = i.maker_id LEFT JOIN ws."user" k ON k.id = i.checker_id
            WHERE i.workspace_id = :ws AND i.deleted_at IS NULL AND (:s = '' OR i.status = :s)
            ORDER BY i.doc_date DESC, i.created_at DESC LIMIT 500"""),
            {"ws": workspace, "s": status},
        ).mappings()
    ]


def detail(conn, workspace, invoice_id) -> dict:
    head = (
        conn.execute(
            text("""
            SELECT i.*, c.legal_name AS customer, c.customer_code, e.name AS entity,
                   m.display_name AS maker, k.display_name AS checker, p.display_name AS poster
            FROM b2b.invoice i JOIN b2b.customer c ON c.id = i.customer_id
            JOIN ws.legal_entity e ON e.id = i.legal_entity_id
            LEFT JOIN ws."user" m ON m.id = i.maker_id LEFT JOIN ws."user" k ON k.id = i.checker_id
            LEFT JOIN ws."user" p ON p.id = i.posted_by
            WHERE i.id = :id AND i.workspace_id = :ws AND i.deleted_at IS NULL"""),
            {"id": invoice_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if head is None:
        raise AppError(404, "NOT_FOUND", "Invoice was not found.")

    def rows(sql):
        return [dict(r) for r in conn.execute(text(sql), {"id": invoice_id}).mappings()]

    lines = rows("""SELECT l.*, v.variant_sku AS sku, w.code AS warehouse,
                      (SELECT COALESCE(sum(cl.qty), 0) FROM b2b.credit_note_line cl
                         JOIN b2b.credit_note n ON n.id = cl.credit_note_id
                        WHERE cl.linked_invoice_line_id = l.id AND n.status IN ('approved','posted')) AS credited_qty,
                      (SELECT COALESCE(sum(cl.taxable), 0) FROM b2b.credit_note_line cl
                         JOIN b2b.credit_note n ON n.id = cl.credit_note_id
                        WHERE cl.linked_invoice_line_id = l.id AND n.status IN ('approved','posted')) AS credited_taxable
                    FROM b2b.invoice_line l JOIN cost.product_variant v ON v.id = l.variant_id
                    JOIN inv.warehouse w ON w.id = l.warehouse_id
                    WHERE l.invoice_id = :id ORDER BY l.line_no""")
    notes = rows("""SELECT n.id, n.doc_no, n.doc_date, n.status, n.reason, n.gst_adjusted, n.taxable_total,
                      n.cgst_total, n.sgst_total, n.igst_total, n.grand_total, n.revision, n.maker_id,
                      n.checker_id, n.gst_deadline
                    FROM b2b.credit_note n WHERE n.linked_invoice_id = :id AND n.deleted_at IS NULL
                    ORDER BY n.created_at""")
    checks = rows("""SELECT candidate_source, rule, outcome, checked_at FROM b2b.dedup_check
                     WHERE invoice_id = :id ORDER BY checked_at DESC LIMIT 20""")
    return dict(head) | {
        "lines": lines,
        "credit_notes": notes,
        "dedup_checks": checks,
        "rate_missing": any(ln["hsn_rate_id"] is None for ln in lines),
    }
