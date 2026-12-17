# ruff: noqa: E501
"""b2b.receipt (append-only; a reversal is a new row), b2b.receipt_allocation (bounded by the
invoice outstanding in a DB trigger), b2b.policy, and the open posted invoices they settle."""

from sqlalchemy import text

LIVE_RECEIPT = (
    "r.reversal_of IS NULL AND NOT EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id)"
)
# F-M05 / CALC-098: TDS withheld on a live receipt stays EXPECTED until its certificate is recorded.
TDS_STATUS = f"""CASE WHEN r.tds_withheld = 0 OR NOT ({LIVE_RECEIPT}) THEN NULL
  WHEN t.id IS NULL THEN 'EXPECTED' ELSE 'RECEIVED' END"""
SETTLED = f"""
  SELECT a.invoice_id, sum(a.allocated_amount) AS paid, sum(a.tds_allocated) AS tds,
         sum(a.bank_charges_allocated) AS charges, sum(a.fx_gain_loss) AS fx_gain
    FROM b2b.receipt_allocation a JOIN b2b.receipt r ON r.id = a.receipt_id
   WHERE a.workspace_id = :ws AND {LIVE_RECEIPT}
   GROUP BY a.invoice_id"""


def open_invoices(conn, workspace, customer_id=None) -> list[dict]:
    """Posted invoices with what is settled and credited, oldest first."""
    return [
        dict(r)
        for r in conn.execute(
            text(f"""
            WITH settled AS ({SETTLED})
            SELECT i.id, i.doc_no, i.doc_date, i.due_date, i.doc_type, i.currency, i.fx_rate, i.grand_total,
                   i.taxable_total, i.customer_id, i.legal_entity_id, i.credit_terms_days, i.realisation_due_date,
                   c.legal_name AS customer, c.customer_code, c.tds_194q_deductor, c.credit_limit,
                   COALESCE(s.paid, 0) AS paid, COALESCE(s.tds, 0) AS tds, COALESCE(s.charges, 0) AS charges,
                   COALESCE(s.fx_gain, 0) AS fx_gain,
                   COALESCE((SELECT sum(n.grand_total) FROM b2b.credit_note n
                             WHERE n.linked_invoice_id = i.id AND n.status = 'posted'), 0) AS credited
            FROM b2b.invoice i JOIN b2b.customer c ON c.id = i.customer_id
            LEFT JOIN settled s ON s.invoice_id = i.id
            WHERE i.workspace_id = :ws AND i.status = 'posted' {"AND i.customer_id = :cust" if customer_id else ""}
            ORDER BY i.doc_date, i.created_at"""),
            {"ws": workspace, "cust": customer_id},
        ).mappings()
    ]


def entity_settings(conn, workspace):
    """Per legal entity: MSME / TDS settings (tax.entity_setting) and the policy (b2b.policy)."""
    return conn.execute(
        text("""SELECT e.id, s.udyam_registered, COALESCE(s.msme_payment_days, 45) AS msme_days,
                       COALESCE(s.tds_194q_rate, 0.001) AS tds_rate, COALESCE(s.tds_threshold, 5000000) AS tds_threshold,
                       COALESCE(p.dso_window_days, 90) AS window, p.ecl_matrix
                FROM ws.legal_entity e LEFT JOIN tax.entity_setting s ON s.legal_entity_id = e.id
                LEFT JOIN b2b.policy p ON p.legal_entity_id = e.id WHERE e.workspace_id = :ws"""),
        {"ws": workspace},
    ).mappings()


def insert_receipt(conn, params: dict):
    """params: ws, e, c, d, mode, ref, amt, cur, fx, tds, sec, chg, u."""
    return conn.execute(
        text("""INSERT INTO b2b.receipt (workspace_id, legal_entity_id, customer_id, receipt_date, mode, bank_ref,
                amount_received, currency, fx_rate, tds_withheld, tds_section, bank_charges, maker_id)
                VALUES (:ws, :e, :c, :d, :mode, :ref, :amt, :cur, :fx, :tds, :sec, :chg, :u) RETURNING id"""),
        params,
    ).scalar_one()


def insert_allocation(conn, params: dict) -> None:
    """params: ws, r, i, a, t, c, g, cur."""
    conn.execute(
        text("""INSERT INTO b2b.receipt_allocation (workspace_id, receipt_id, invoice_id, allocated_amount,
                tds_allocated, bank_charges_allocated, fx_gain_loss, currency)
                VALUES (:ws, :r, :i, :a, :t, :c, :g, :cur)"""),
        params,
    )


def original_receipt(conn, workspace, receipt_id):
    return (
        conn.execute(
            text(
                "SELECT * FROM b2b.receipt WHERE id = :id AND workspace_id = :ws AND reversal_of IS NULL"
            ),
            {"id": receipt_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def insert_reversal(conn, receipt_id, day, reason: str, user_id):
    """The reversal row's id, or None when the receipt is already reversed."""
    return conn.execute(
        text("""INSERT INTO b2b.receipt (workspace_id, legal_entity_id, customer_id, receipt_date, mode, bank_ref,
                amount_received, currency, fx_rate, tds_withheld, tds_section, bank_charges, reversal_of, reason, maker_id)
                SELECT workspace_id, legal_entity_id, customer_id, :d, mode, bank_ref, amount_received, currency, fx_rate,
                       tds_withheld, tds_section, bank_charges, id, :reason, :u FROM b2b.receipt WHERE id = :id
                ON CONFLICT DO NOTHING RETURNING id"""),
        {"d": day, "reason": reason, "u": user_id, "id": receipt_id},
    ).scalar_one_or_none()


def list_receipts(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text(f"""
        SELECT r.id, r.receipt_date, r.mode, r.bank_ref, r.amount_received, r.currency, r.fx_rate, r.tds_withheld,
               r.tds_section, r.bank_charges, r.reversal_of, r.reason, c.legal_name AS customer,
               EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id) AS reversed,
               COALESCE((SELECT sum(a.allocated_amount + a.tds_allocated + a.bank_charges_allocated)
                         FROM b2b.receipt_allocation a WHERE a.receipt_id = r.id), 0) AS allocated,
               {TDS_STATUS} AS tds_status, t.form AS tds_form, t.certificate_ref, t.certificate_date
        FROM b2b.receipt r JOIN b2b.customer c ON c.id = r.customer_id
        LEFT JOIN b2b.tds_certificate t ON t.receipt_id = r.id
        WHERE r.workspace_id = :ws ORDER BY r.receipt_date DESC, r.created_at DESC LIMIT 300"""),
            {"ws": workspace},
        ).mappings()
    ]


def policies(conn, workspace):
    return conn.execute(
        text("""SELECT e.id AS legal_entity_id, e.name, COALESCE(p.dso_window_days, 90) AS dso_window_days,
                   p.ecl_matrix, COALESCE(p.stock_deduction, false) AS stock_deduction, p.revision
            FROM ws.legal_entity e LEFT JOIN b2b.policy p ON p.legal_entity_id = e.id
            WHERE e.workspace_id = :ws AND e.active AND e.country IN ('IN', 'India') ORDER BY e.name"""),
        {"ws": workspace},
    ).mappings()


def lock_policy_revision(conn, workspace, entity_id):
    return conn.execute(
        text(
            "SELECT revision FROM b2b.policy WHERE legal_entity_id = :e AND workspace_id = :ws FOR UPDATE"
        ),
        {"e": entity_id, "ws": workspace},
    ).scalar_one_or_none()


def upsert_policy(conn, workspace, entity_id, user_id, body: dict) -> None:
    conn.execute(
        text("""INSERT INTO b2b.policy (legal_entity_id, workspace_id, dso_window_days, ecl_matrix, stock_deduction, updated_by)
                VALUES (:e, :ws, :w, CAST(:m AS jsonb), :sd, :u)
                ON CONFLICT (legal_entity_id) DO UPDATE SET dso_window_days = EXCLUDED.dso_window_days,
                  ecl_matrix = EXCLUDED.ecl_matrix, stock_deduction = EXCLUDED.stock_deduction,
                  updated_by = EXCLUDED.updated_by, updated_at = now(), revision = b2b.policy.revision + 1"""),
        {
            "e": entity_id,
            "ws": workspace,
            "w": body["dso_window_days"],
            "m": body["ecl_matrix_json"],
            "sd": body["stock_deduction"],
            "u": user_id,
        },
    )


def tds_totals(conn, workspace) -> dict:
    """TDS withheld on live receipts in INR at the receipt rate, by certificate status."""
    row = (
        conn.execute(
            text(f"""SELECT COALESCE(sum(r.tds_withheld * r.fx_rate) FILTER (WHERE t.id IS NULL), 0) AS expected,
                        COALESCE(sum(r.tds_withheld * r.fx_rate) FILTER (WHERE t.id IS NOT NULL), 0) AS received
                 FROM b2b.receipt r LEFT JOIN b2b.tds_certificate t ON t.receipt_id = r.id
                 WHERE r.workspace_id = :ws AND r.tds_withheld > 0 AND {LIVE_RECEIPT}"""),
            {"ws": workspace},
        )
        .mappings()
        .one()
    )
    return dict(row)


def is_reversed(conn, receipt_id) -> bool:
    return conn.execute(
        text("SELECT EXISTS (SELECT 1 FROM b2b.receipt WHERE reversal_of = :id)"),
        {"id": receipt_id},
    ).scalar_one()


def insert_certificate(conn, workspace, receipt_id, user_id, body: dict):
    """The certificate row's id, or None when the receipt already has one (set once)."""
    return conn.execute(
        text("""INSERT INTO b2b.tds_certificate (workspace_id, receipt_id, form, certificate_ref, certificate_date,
                recorded_by) VALUES (:ws, :r, :f, :ref, :d, :u)
                ON CONFLICT (receipt_id) DO NOTHING RETURNING id"""),
        {
            "ws": workspace,
            "r": receipt_id,
            "f": body["form"],
            "ref": body["certificate_ref"],
            "d": body["certificate_date"],
            "u": user_id,
        },
    ).scalar_one_or_none()
