# ruff: noqa: E501
"""b2b.invoice and b2b.invoice_line: drafts, the life-cycle updates (approve, post, cancel,
compliance references), duplicate-check candidates and records (b2b.dedup_check), and the reads.
Posted rows are immutable in the database (REQ-180 triggers); the service maps their errors."""

from sqlalchemy import text

LINE_KEYS = (
    "variant_id",
    "hsn",
    "tax_code",
    "qty",
    "list_price",
    "disc_pct",
    "warehouse_id",
    "foc",
    "description",
)
TOTALS_SET = """freight_taxable = :ft, freight_gst_rate = :fr, freight_cgst = :fc, freight_sgst = :fs,
  freight_igst = :fi, taxable_total = :tt, cgst_total = :ct, sgst_total = :st, igst_total = :it,
  grand_total = :gt, vat_total = :vt, freight_vat = :fv"""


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
        "vt": totals.vat_total,
        "fv": totals.freight_tax[3],
    }


# ---- document context (seller store, supplier state, known lines) --------------------------
def b2b_store(conn, workspace, entity):
    """The entity's B2B store (id, currency) or None."""
    return (
        conn.execute(
            text("""SELECT id, currency FROM ws.store WHERE workspace_id = :ws AND legal_entity_id = :e
                AND channel = 'b2b' AND active ORDER BY created_at LIMIT 1"""),
            {"ws": workspace, "e": entity},
        )
        .mappings()
        .first()
    )


def supplier_state(conn, entity):
    return conn.execute(
        text("SELECT state_code FROM tax.entity_setting WHERE legal_entity_id = :e"), {"e": entity}
    ).scalar_one_or_none()


def realisation_months(conn, entity):
    return conn.execute(
        text("SELECT export_realisation_months FROM tax.entity_setting WHERE legal_entity_id = :e"),
        {"e": entity},
    ).scalar_one_or_none()


def known_variants_and_warehouses(conn, workspace):
    return conn.execute(
        text("""SELECT (SELECT array_agg(id::text) FROM cost.product_variant WHERE workspace_id = :ws),
                       (SELECT array_agg(id::text) FROM inv.warehouse WHERE workspace_id = :ws)"""),
        {"ws": workspace},
    ).one()


# ---- drafts ---------------------------------------------------------------------------------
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
              hsn, tax_code, qty, list_price, disc_pct, invoice_discount_alloc, taxable, hsn_rate_id,
              vat_rate_id, gst_rate, cgst, sgst, igst, vat, currency, warehouse_id, foc)
            VALUES (:ws, :inv, :n, :v, :d, :hsn, :tc, :qty, :lp, :disc, :alloc, :tx, :rid, :vrid, :rate,
              :c, :s, :i, :vat, :cur, :wh, :foc)"""),
            {
                "ws": workspace,
                "inv": invoice_id,
                "n": n,
                "v": ln["variant_id"],
                "d": ln.get("description"),
                "hsn": ln["hsn"],
                "tc": ln.get("tax_code"),
                "qty": i.qty,
                "lp": i.list_price,
                "disc": i.disc_pct,
                "alloc": o.alloc,
                "tx": o.taxable,
                "rid": r.id if r and ln["hsn"] else None,
                "vrid": r.id if r and ln.get("tax_code") else None,
                "rate": i.rate,
                "c": o.cgst,
                "s": o.sgst,
                "i": o.igst,
                "vat": o.vat,
                "cur": currency,
                "wh": ln["warehouse_id"],
                "foc": i.foc,
            },
        )


def insert(conn, params: dict):
    return conn.execute(
        text("""
        INSERT INTO b2b.invoice (workspace_id, legal_entity_id, store_id, customer_id, doc_date,
          fy, doc_type, fx_rate, supply_type, supplier_state_code, place_of_supply, export_lut, currency,
          salesperson_id, territory_id, credit_terms_days, due_date, invoice_discount,
          freight_charged, freight_borne, is_intercompany, counterparty_legal_entity_id,
          external_ref_type, external_ref, source, import_batch_id, maker_id, notes, price_list_id,
          discount_reason)
        VALUES (:ws, :legal_entity_id, :store_id, :cust, :d, tax.india_fy(:d), :doc_type, :fx_rate, :supply_type,
          :supplier_state_code, :place_of_supply, :lut_mode, :currency, :sp, :ter,
          :terms, :due, :disc, :fc_in, :fb, :is_ic, :ic, :rt, :ref, :src, :batch, :u,
          :notes, :pl, :dr)
        RETURNING id"""),
        params,
    ).scalar_one()


def set_totals(conn, invoice_id, totals) -> None:
    conn.execute(
        text(f"UPDATE b2b.invoice SET {TOTALS_SET} WHERE id = :id"),
        {"id": invoice_id, **totals_params(totals)},
    )


def update_draft(conn, params: dict) -> None:
    """params: id, ws, the header fields and totals_params()."""
    conn.execute(
        text(f"""
        UPDATE b2b.invoice SET customer_id = :cust, doc_date = :d, supply_type = :supply_type,
          place_of_supply = :place_of_supply, export_lut = :lut_mode, doc_type = :doc_type,
          currency = :currency, fx_rate = :fx_rate,
          credit_terms_days = :terms, due_date = :due, invoice_discount = :disc,
          freight_charged = :fc_in, freight_borne = :fb, is_intercompany = :is_ic,
          counterparty_legal_entity_id = :ic, external_ref_type = :rt, external_ref = :ref,
          salesperson_id = :sp, territory_id = :ter, notes = :notes, price_list_id = :pl,
          discount_reason = :dr,
          dedup_status = 'unchecked', {TOTALS_SET}, updated_at = now(), revision = revision + 1
        WHERE id = :id AND workspace_id = :ws"""),
        params,
    )


def soft_delete(conn, workspace, invoice_id) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET deleted_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"id": invoice_id, "ws": workspace},
    )


# ---- duplicate check (CALC-100) -------------------------------------------------------------
def dedup_candidates(conn, workspace, entity, ref: str, lo, hi):
    """Shopify draft orders and Amazon Business orders matching the reference or the date window."""
    return conn.execute(
        text("""
        SELECT id, external_reference, order_total, (order_ts AT TIME ZONE 'UTC')::date AS day,
               CASE WHEN channel = 'shopify' THEN 'shopify_draft_order' ELSE 'amazon_business_order' END AS src
        FROM ledger.order_header
        WHERE workspace_id = :ws AND legal_entity_id = :e
          AND ((channel = 'shopify' AND sales_channel_detail = 'draft_orders')
               OR (channel = 'amazon' AND is_business_order))
          AND (upper(regexp_replace(external_reference, '\\s', '', 'g')) = :ref
               OR order_ts BETWEEN CAST(:lo AS date) AND CAST(:hi AS date))"""),
        {"ws": workspace, "e": entity, "ref": ref, "lo": lo, "hi": hi},
    ).mappings()


def record_dedup(conn, workspace, invoice_id, source: str, ref, rule: str, outcome: str) -> None:
    conn.execute(
        text("""INSERT INTO b2b.dedup_check (workspace_id, invoice_id, candidate_source,
                candidate_ref, rule, outcome) VALUES (:ws, :inv, :src, :ref, :rule, :out)"""),
        {
            "ws": workspace,
            "inv": invoice_id,
            "src": source,
            "ref": ref,
            "rule": rule,
            "out": outcome,
        },
    )


# ---- life-cycle -----------------------------------------------------------------------------
def stored_lines(conn, invoice_id) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text(
                f"SELECT {', '.join(LINE_KEYS)}, hsn_rate_id, vat_rate_id FROM b2b.invoice_line "
                "WHERE invoice_id = :id ORDER BY line_no"
            ),
            {"id": invoice_id},
        ).mappings()
    ]


def set_dedup_status(conn, workspace, invoice_id, status: str) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET dedup_status = :s, revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"s": status, "id": invoice_id, "ws": workspace},
    )


def override_dedup(conn, workspace, invoice_id, user_id, reason: str) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET dedup_status = 'overridden', dedup_override_reason = :r,
                dedup_override_by = :u, revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"r": reason, "u": user_id, "id": invoice_id, "ws": workspace},
    )


def approve(conn, workspace, invoice_id, user_id, lut, customer_id, due, dedup, totals) -> None:
    conn.execute(
        text(f"""UPDATE b2b.invoice SET {TOTALS_SET}, status = 'approved', checker_id = :u,
                 approved_at = now(), lut_id = :lut, realisation_due_date = :rdue, customer_snapshot = (SELECT jsonb_build_object('legal_name', legal_name, 'gstin', gstin,
                   'state_code', state_code, 'customer_code', customer_code) FROM b2b.customer WHERE id = :cust), dedup_status = :dd,
                 updated_at = now(), revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {
            "u": user_id,
            "lut": lut,
            "cust": customer_id,
            "rdue": due,
            "dd": dedup,
            "id": invoice_id,
            "ws": workspace,
            **totals_params(totals),
        },
    )


def reopen(conn, workspace, invoice_id) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET status = 'draft', updated_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"id": invoice_id, "ws": workspace},
    )


def post(conn, workspace, invoice_id, user_id, doc_no: str, mode: str) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET status = 'posted', doc_no = :no, numbering_mode = :m,
                posted_at = now(), posted_by = :u, updated_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"no": doc_no, "m": mode, "u": user_id, "id": invoice_id, "ws": workspace},
    )


def cancel(conn, workspace, invoice_id, user_id, reason: str, credit_note_id) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET status = 'cancelled', cancelled_at = now(), cancelled_by = :u,
                cancel_reason = :r, cancel_credit_note_id = :cn, updated_at = now(),
                revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"u": user_id, "r": reason, "cn": credit_note_id, "id": invoice_id, "ws": workspace},
    )


def set_compliance_refs(conn, workspace, invoice_id, values: dict) -> None:
    conn.execute(
        text("""UPDATE b2b.invoice SET irn = :irn, irn_ack_date = :irn_ack_date, ewb_no = :ewb_no,
                ewb_date = :ewb_date, shipping_bill_no = :shipping_bill_no,
                shipping_bill_date = :shipping_bill_date, port_code = :port_code, updated_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"id": invoice_id, "ws": workspace, **values},
    )


# ---- reads ----------------------------------------------------------------------------------
def list_invoices(conn, workspace, status: str = "") -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT i.id, i.doc_no, i.doc_date, i.status, i.supply_type, i.place_of_supply,
                   i.taxable_total, i.cgst_total, i.sgst_total, i.igst_total, i.vat_total, i.grand_total, i.currency,
                   i.dedup_status, i.external_ref, i.revision, i.source, i.discount_reason, c.legal_name AS customer,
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


def head(conn, workspace, invoice_id):
    return (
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


def detail_parts(conn, invoice_id) -> tuple[list[dict], list[dict], list[dict]]:
    """(lines with credited quantities, linked credit notes, last duplicate checks)."""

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
                      n.cgst_total, n.sgst_total, n.igst_total, n.vat_total, n.grand_total, n.revision, n.maker_id,
                      n.checker_id, n.gst_deadline
                    FROM b2b.credit_note n WHERE n.linked_invoice_id = :id AND n.deleted_at IS NULL
                    ORDER BY n.created_at""")
    checks = rows("""SELECT candidate_source, rule, outcome, checked_at FROM b2b.dedup_check
                     WHERE invoice_id = :id ORDER BY checked_at DESC LIMIT 20""")
    return lines, notes, checks
