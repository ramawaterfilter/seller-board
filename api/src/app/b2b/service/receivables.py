# ruff: noqa: E501
"""Receivables and collections (WP-31 slice 31b; F-M05, SCR-125, CALC-098, CALC-099, CALC-103).
Receipts are append-only (a reversal is a new row); allocations go to posted invoices only and
never below zero outstanding (DB trigger). TDS withheld is a recoverable asset, never bad debt.
Export receivables stay in the invoice currency; INR is at the invoice rate, and the gain or loss
at the receipt rate is recorded on the allocation (CALC-099). ⚠ settings need CA confirmation."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.b2b.domain.receivables import BUCKETS, dso, ecl, receivable, tds_incremental
from app.b2b.service.common import dec, guarded
from app.errors import AppError

ZERO = Decimal(0)
LIVE_RECEIPT = (
    "r.reversal_of IS NULL AND NOT EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id)"
)
SETTLED = f"""
  SELECT a.invoice_id, sum(a.allocated_amount) AS paid, sum(a.tds_allocated) AS tds,
         sum(a.bank_charges_allocated) AS charges, sum(a.fx_gain_loss) AS fx_gain
    FROM b2b.receipt_allocation a JOIN b2b.receipt r ON r.id = a.receipt_id
   WHERE a.workspace_id = :ws AND {LIVE_RECEIPT}
   GROUP BY a.invoice_id"""
DEFAULT_ECL = {"0-30": "0.005", "31-45": "0.01", "46-60": "0.05", "61-90": "0.10", ">90": "0.25"}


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


def _settings(conn, workspace) -> dict:
    rows = conn.execute(
        text("""SELECT e.id, s.udyam_registered, COALESCE(s.msme_payment_days, 45) AS msme_days,
                       COALESCE(s.tds_194q_rate, 0.001) AS tds_rate, COALESCE(s.tds_threshold, 5000000) AS tds_threshold,
                       COALESCE(p.dso_window_days, 90) AS window, p.ecl_matrix
                FROM ws.legal_entity e LEFT JOIN tax.entity_setting s ON s.legal_entity_id = e.id
                LEFT JOIN b2b.policy p ON p.legal_entity_id = e.id WHERE e.workspace_id = :ws"""),
        {"ws": workspace},
    ).mappings()
    return {r["id"]: dict(r) | {"ecl_matrix": r["ecl_matrix"] or DEFAULT_ECL} for r in rows}


def aging(conn, workspace, as_of: date | None = None) -> dict:
    """SCR-125: open invoices by age, customer totals with DSO and ECL, and the aging buckets."""
    as_of = as_of or datetime.now(UTC).date()
    settings = _settings(conn, workspace)
    rows, cum = [], {}
    for inv in open_invoices(conn, workspace):
        s = settings[inv["legal_entity_id"]]
        key = (
            inv["customer_id"],
            inv["doc_date"].year if inv["doc_date"].month >= 4 else inv["doc_date"].year - 1,
        )
        before = cum.get(key, ZERO)
        cum[key] = before + inv["taxable_total"] * inv["fx_rate"]
        expected_tds = (
            tds_incremental(
                s["tds_rate"], inv["taxable_total"] * inv["fx_rate"], before, s["tds_threshold"]
            )
            if inv["tds_194q_deductor"]
            else ZERO
        )
        r = receivable(
            inv["grand_total"],
            inv["paid"] + inv["charges"],
            inv["tds"],
            inv["credited"],
            inv["doc_date"],
            as_of,
            inv["credit_terms_days"],
            s["udyam_registered"],
            s["msme_days"],
        )
        if r["outstanding"] == 0 and inv["doc_date"] < as_of - timedelta(days=s["window"]):
            continue
        rows.append(
            inv
            | r
            | {
                "outstanding_inr": r["outstanding"] * inv["fx_rate"],
                "expected_tds": expected_tds,
                "realisation_overdue": inv["realisation_due_date"] is not None
                and r["outstanding"] > 0
                and as_of > inv["realisation_due_date"],
            }
        )
    customers: dict = {}
    for r in rows:
        c = customers.setdefault(
            r["customer_id"],
            {
                "customer_id": r["customer_id"],
                "customer": r["customer"],
                "customer_code": r["customer_code"],
                "legal_entity_id": r["legal_entity_id"],
                "credit_limit": r["credit_limit"],
                "outstanding": ZERO,
                "overdue": ZERO,
                "buckets": dict.fromkeys(BUCKETS, ZERO),
                "credit_sales": ZERO,
                "msme_overdue": 0,
                "tds_recorded": ZERO,
            },
        )
        c["outstanding"] += r["outstanding_inr"]
        c["buckets"][r["bucket"]] += r["outstanding_inr"]
        c["tds_recorded"] += r["tds"] * r["fx_rate"]
        if r["days_overdue"] > 0:
            c["overdue"] += r["outstanding_inr"]
        if r["msme_flag"]:
            c["msme_overdue"] += 1
        if r["doc_date"] > as_of - timedelta(days=settings[r["legal_entity_id"]]["window"]):
            c["credit_sales"] += r["grand_total"] * r["fx_rate"]
    totals = dict.fromkeys(BUCKETS, ZERO)
    total_ecl = ZERO
    for c in customers.values():
        s = settings[c["legal_entity_id"]]
        c["dso"] = dso(c["outstanding"], c["credit_sales"], s["window"])
        c["ecl"] = ecl([(c["buckets"][b], dec(s["ecl_matrix"].get(b, "0"))) for b in BUCKETS])
        c["available_credit"] = (
            None if c["credit_limit"] is None else c["credit_limit"] - c["outstanding"]
        )
        for b in BUCKETS:
            totals[b] += c["buckets"][b]
        total_ecl += c["ecl"]
    return {
        "as_of": as_of,
        "invoices": rows,
        "customers": list(customers.values()),
        "buckets": totals,
        "outstanding": sum(totals.values(), ZERO),
        "ecl": total_ecl,
        "udyam_unknown": any(s["udyam_registered"] is None for s in settings.values()),
    }


def record_receipt(conn, workspace, user_id, body: dict) -> dict:
    """A receipt with explicit allocations, or FIFO to the oldest open invoices in its currency."""
    customer = (
        conn.execute(
            text(
                "SELECT id, legal_entity_id FROM b2b.customer WHERE id = :c AND workspace_id = :ws"
            ),
            {"c": body["customer_id"], "ws": workspace},
        )
        .mappings()
        .first()
    )
    if customer is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    amount, tds, charges = (
        dec(body["amount_received"]),
        dec(body.get("tds_withheld") or 0),
        dec(body.get("bank_charges") or 0),
    )
    fx = dec(body.get("fx_rate") or 1)
    if amount + tds + charges <= 0:
        raise AppError(422, "VALIDATION_ERROR", "Enter the amount received, TDS or bank charges.")
    if body["currency"] == "INR" and fx != 1:
        raise AppError(422, "VALIDATION_ERROR", "INR receipts have a rate of 1.")
    invoices = {str(i["id"]): i for i in open_invoices(conn, workspace, customer["id"])}
    receipt_id = conn.execute(
        text("""INSERT INTO b2b.receipt (workspace_id, legal_entity_id, customer_id, receipt_date, mode, bank_ref,
                amount_received, currency, fx_rate, tds_withheld, tds_section, bank_charges, maker_id)
                VALUES (:ws, :e, :c, :d, :mode, :ref, :amt, :cur, :fx, :tds, :sec, :chg, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": customer["legal_entity_id"],
            "c": customer["id"],
            "d": body["receipt_date"],
            "mode": body["mode"],
            "ref": body.get("bank_ref"),
            "amt": amount,
            "cur": body["currency"],
            "fx": fx,
            "tds": tds,
            "sec": body.get("tds_section"),
            "chg": charges,
            "u": user_id,
        },
    ).scalar_one()
    if body.get("allocations"):
        plan = [
            (
                a["invoice_id"],
                dec(a.get("amount") or 0),
                dec(a.get("tds") or 0),
                dec(a.get("bank_charges") or 0),
            )
            for a in body["allocations"]
        ]
    else:
        plan, pool = [], [amount, tds, charges]
        for inv in invoices.values():
            if inv["currency"] != body["currency"]:
                continue
            open_ = inv["grand_total"] - inv["paid"] - inv["tds"] - inv["charges"] - inv["credited"]
            parts = []
            for k in range(3):
                take = min(open_, pool[k])
                parts.append(take)
                pool[k] -= take
                open_ -= take
            if any(parts):
                plan.append((inv["id"], *parts))
            if not any(pool):
                break
    allocated = []
    with guarded(conn):
        for invoice_id, paid, a_tds, a_chg in plan:
            inv = invoices.get(str(invoice_id))
            if inv is None:
                raise AppError(
                    422,
                    "ALLOCATION_INVOICE_NOT_POSTED",
                    "Allocate only to this customer's posted invoices.",
                )
            if inv["currency"] != body["currency"]:
                raise AppError(
                    422, "CURRENCY_MISMATCH", "The receipt and invoice currencies differ."
                )
            gain = paid * (fx - inv["fx_rate"])  # CALC-099: realised FX difference, never Sales
            conn.execute(
                text("""INSERT INTO b2b.receipt_allocation (workspace_id, receipt_id, invoice_id, allocated_amount,
                        tds_allocated, bank_charges_allocated, fx_gain_loss, currency)
                        VALUES (:ws, :r, :i, :a, :t, :c, :g, :cur)"""),
                {
                    "ws": workspace,
                    "r": receipt_id,
                    "i": invoice_id,
                    "a": paid,
                    "t": a_tds,
                    "c": a_chg,
                    "g": gain,
                    "cur": body["currency"],
                },
            )
            allocated.append(
                {
                    "invoice_id": invoice_id,
                    "amount": paid,
                    "tds": a_tds,
                    "bank_charges": a_chg,
                    "fx_gain_loss": gain,
                }
            )
    return {
        "id": receipt_id,
        "allocations": allocated,
        "unallocated": amount
        + tds
        + charges
        - sum((a["amount"] + a["tds"] + a["bank_charges"] for a in allocated), ZERO),
    }


def reverse_receipt(conn, workspace, user_id, receipt_id, reason: str) -> dict:
    """A bounced cheque or a wrong entry: a new reversal row; the original stays as evidence."""
    r = (
        conn.execute(
            text(
                "SELECT * FROM b2b.receipt WHERE id = :id AND workspace_id = :ws AND reversal_of IS NULL"
            ),
            {"id": receipt_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if r is None:
        raise AppError(404, "NOT_FOUND", "Receipt was not found.")
    row = conn.execute(
        text("""INSERT INTO b2b.receipt (workspace_id, legal_entity_id, customer_id, receipt_date, mode, bank_ref,
                amount_received, currency, fx_rate, tds_withheld, tds_section, bank_charges, reversal_of, reason, maker_id)
                SELECT workspace_id, legal_entity_id, customer_id, :d, mode, bank_ref, amount_received, currency, fx_rate,
                       tds_withheld, tds_section, bank_charges, id, :reason, :u FROM b2b.receipt WHERE id = :id
                ON CONFLICT DO NOTHING RETURNING id"""),
        {"d": datetime.now(UTC).date(), "reason": reason, "u": user_id, "id": receipt_id},
    ).scalar_one_or_none()
    if row is None:
        raise AppError(409, "ALREADY_REVERSED", "This receipt is already reversed.")
    return {"id": row, "reversal_of": receipt_id}


def list_receipts(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
        SELECT r.id, r.receipt_date, r.mode, r.bank_ref, r.amount_received, r.currency, r.fx_rate, r.tds_withheld,
               r.bank_charges, r.reversal_of, r.reason, c.legal_name AS customer,
               EXISTS (SELECT 1 FROM b2b.receipt x WHERE x.reversal_of = r.id) AS reversed,
               COALESCE((SELECT sum(a.allocated_amount + a.tds_allocated + a.bank_charges_allocated)
                         FROM b2b.receipt_allocation a WHERE a.receipt_id = r.id), 0) AS allocated
        FROM b2b.receipt r JOIN b2b.customer c ON c.id = r.customer_id
        WHERE r.workspace_id = :ws ORDER BY r.receipt_date DESC, r.created_at DESC LIMIT 300"""),
            {"ws": workspace},
        ).mappings()
    ]


def policy(conn, workspace) -> list[dict]:
    return [
        dict(r) | {"ecl_matrix": r["ecl_matrix"] or DEFAULT_ECL}
        for r in conn.execute(
            text("""SELECT e.id AS legal_entity_id, e.name, COALESCE(p.dso_window_days, 90) AS dso_window_days,
                       p.ecl_matrix, COALESCE(p.stock_deduction, false) AS stock_deduction, p.revision
                FROM ws.legal_entity e LEFT JOIN b2b.policy p ON p.legal_entity_id = e.id
                WHERE e.workspace_id = :ws AND e.active AND e.country IN ('IN', 'India') ORDER BY e.name"""),
            {"ws": workspace},
        ).mappings()
    ]


def put_policy(conn, workspace, user_id, entity_id, body: dict) -> dict:
    current = conn.execute(
        text(
            "SELECT revision FROM b2b.policy WHERE legal_entity_id = :e AND workspace_id = :ws FOR UPDATE"
        ),
        {"e": entity_id, "ws": workspace},
    ).scalar_one_or_none()
    if current != body.get("revision"):
        raise AppError(409, "REVISION_CONFLICT", "The policy changed; reload and try again.")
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
    return {"legal_entity_id": entity_id, "revision": (current or 0) + 1}
