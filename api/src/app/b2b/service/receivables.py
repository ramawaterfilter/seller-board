# ruff: noqa: E501
"""Receivables and collections (WP-31 slice 31b; F-M05, SCR-125, CALC-098, CALC-099, CALC-103).
Receipts are append-only (a reversal is a new row); allocations go to posted invoices only and
never below zero outstanding (DB trigger). TDS withheld is a recoverable asset, never bad debt.
Export receivables stay in the invoice currency; the entity's base currency (INR for GST entities,
the store currency of a VAT_SELLER entity, CC-002) is at the invoice rate, and the gain or loss at
the receipt rate is recorded on the allocation (CALC-099). Totals are per base currency, never
summed across currencies. ⚠ settings need CA confirmation.
SQL in repo/receivables.py."""

import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.b2b.domain.receivables import (
    BUCKETS,
    dso,
    ecl,
    receivable,
    tds_incremental,
    tds_quarter_status,
)
from app.b2b.repo import customers as customer_repo
from app.b2b.repo import receivables as repo
from app.b2b.service.common import b2b_regime, base_currency, dec, guarded
from app.errors import AppError
from app.profit.service.report import today_in

ZERO = Decimal(0)
DEFAULT_ECL = {"0-30": "0.005", "31-45": "0.01", "46-60": "0.05", "61-90": "0.10", ">90": "0.25"}


def open_invoices(conn, workspace, customer_id=None) -> list[dict]:
    """Posted invoices with what is settled and credited, oldest first."""
    return repo.open_invoices(conn, workspace, customer_id)


def _settings(conn, workspace) -> dict:
    out = {}
    for r in repo.entity_settings(conn, workspace):
        base = "INR" if r["tax_regime"] == "GST_SELLER" else None
        out[r["id"]] = dict(r) | {"ecl_matrix": r["ecl_matrix"] or DEFAULT_ECL, "base": base}
    return out


def _base(conn, workspace, settings: dict, entity) -> str:
    s = settings[entity]
    if s["base"] is None:
        s["base"] = base_currency(conn, workspace, entity)
    return s["base"]


def aging(conn, workspace, as_of: date | None = None) -> dict:
    """SCR-125: open invoices by age, customer totals with DSO and ECL, and the aging buckets."""
    as_of = as_of or today_in(repo.business_timezone(conn, workspace))  # CALC-098 business date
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
            if inv["tds_194q_deductor"] and s["tax_regime"] == "GST_SELLER"  # 194Q is Indian law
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
                "base_currency": _base(conn, workspace, settings, inv["legal_entity_id"]),
                "outstanding_base": r["outstanding"] * inv["fx_rate"],
                "outstanding_inr": r["outstanding"] * inv["fx_rate"],  # alias; removed with PR 3's web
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
                "base_currency": r["base_currency"],
                "credit_limit": r["credit_limit"],
                "outstanding": ZERO,
                "overdue": ZERO,
                "buckets": dict.fromkeys(BUCKETS, ZERO),
                "credit_sales": ZERO,
                "msme_overdue": 0,
                "tds_recorded": ZERO,
            },
        )
        c["outstanding"] += r["outstanding_base"]
        c["buckets"][r["bucket"]] += r["outstanding_base"]
        c["tds_recorded"] += r["tds"] * r["fx_rate"]
        if r["days_overdue"] > 0:
            c["overdue"] += r["outstanding_base"]
        if r["msme_flag"]:
            c["msme_overdue"] += 1
        if r["doc_date"] > as_of - timedelta(days=settings[r["legal_entity_id"]]["window"]):
            c["credit_sales"] += r["grand_total"] * r["fx_rate"]
    by_currency: dict = {}  # one total per base currency; INR stays at the top level (alias)
    for c in customers.values():
        s = settings[c["legal_entity_id"]]
        c["dso"] = dso(c["outstanding"], c["credit_sales"], s["window"])
        c["ecl"] = ecl([(c["buckets"][b], dec(s["ecl_matrix"].get(b, "0"))) for b in BUCKETS])
        c["available_credit"] = (
            None if c["credit_limit"] is None else c["credit_limit"] - c["outstanding"]
        )
        t = by_currency.setdefault(
            c["base_currency"], {"buckets": dict.fromkeys(BUCKETS, ZERO), "ecl": ZERO}
        )
        for b in BUCKETS:
            t["buckets"][b] += c["buckets"][b]
        t["ecl"] += c["ecl"]
    for t in by_currency.values():
        t["outstanding"] = sum(t["buckets"].values(), ZERO)
    inr = by_currency.get("INR", {"buckets": dict.fromkeys(BUCKETS, ZERO), "ecl": ZERO, "outstanding": ZERO})
    return {
        "as_of": as_of,
        "invoices": rows,
        "customers": list(customers.values()),
        "base_currency": "INR",
        "buckets": inr["buckets"],
        "outstanding": inr["outstanding"],
        "ecl": inr["ecl"],
        "by_currency": by_currency,
        "tds": repo.tds_totals(conn, workspace),
        "udyam_unknown": any(s["udyam_registered"] is None for s in settings.values()),
    }


def record_receipt(conn, workspace, user_id, body: dict) -> dict:
    """A receipt with explicit allocations, or FIFO to the oldest open invoices in its currency.
    The receipt currency defaults to the customer's; fx_rate is the rate to the entity's base
    currency (1 when they are the same; required otherwise, CALC-099)."""
    customer = customer_repo.entity_of(conn, workspace, body["customer_id"])
    if customer is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    base = base_currency(conn, workspace, customer["legal_entity_id"])
    body = dict(body) | {"currency": body.get("currency") or customer["currency"]}
    amount, tds, charges = (
        dec(body["amount_received"]),
        dec(body.get("tds_withheld") or 0),
        dec(body.get("bank_charges") or 0),
    )
    if amount + tds + charges <= 0:
        raise AppError(400, "VALIDATION_ERROR", "Enter the amount received, TDS or bank charges.")
    if (tds > 0 or body.get("tds_section")) and b2b_regime(conn, customer["legal_entity_id"]) != "GST_SELLER":
        # s.194Q is Indian law; the TDS pool is INR only and never absorbs a VAT entity's receipt
        raise AppError(400, "VALIDATION_ERROR", "TDS under section 194Q applies to GST_SELLER entities only.")
    if body["currency"] != base and not body.get("fx_rate"):
        # CALC-099: the receipt-date rate drives the realised FX gain / loss; 1 is never assumed
        raise AppError(422, "FX_RATE_REQUIRED", f"Enter the rate to {base} on the receipt date.")
    fx = dec(body.get("fx_rate") or 1)
    if fx <= 0:  # "0" passes the wire pattern; the DB CHECK would answer 500
        raise AppError(400, "VALIDATION_ERROR", "The exchange rate must be above zero.")
    if body["currency"] == base and fx != 1:
        raise AppError(400, "VALIDATION_ERROR", f"{base} receipts have a rate of 1.")
    invoices = {str(i["id"]): i for i in open_invoices(conn, workspace, customer["id"])}
    receipt_id = repo.insert_receipt(
        conn,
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
    )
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
            repo.insert_allocation(
                conn,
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
    r = repo.original_receipt(conn, workspace, receipt_id)
    if r is None:
        raise AppError(404, "NOT_FOUND", "Receipt was not found.")
    today = today_in(repo.business_timezone(conn, workspace))  # the reversal's business date
    row = repo.insert_reversal(conn, receipt_id, today, reason, user_id)
    if row is None:
        raise AppError(409, "ALREADY_REVERSED", "This receipt is already reversed.")
    return {"id": row, "reversal_of": receipt_id}


def record_quarter_certificate(conn, workspace, user_id, body: dict) -> dict:
    """F-M05 (owner decision 2026-12-17): one TDS certificate (number, date, amount in INR) per
    customer x Indian FY quarter; it clears the EXPECTED TDS on that customer's receipts dated in
    the quarter. Recorded once. Rates and thresholds stay settings (⚠ UNVERIFIED)."""
    customer = customer_repo.entity_of(conn, workspace, body["customer_id"])
    if customer is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    if b2b_regime(conn, customer["legal_entity_id"]) != "GST_SELLER":
        raise AppError(400, "VALIDATION_ERROR", "TDS certificates apply to GST_SELLER entities only.")
    start, end = body["fy"].split("-")
    if (int(start) + 1) % 100 != int(end):
        raise AppError(
            400,
            "VALIDATION_ERROR",
            "Financial year is written like 2026-27.",
            {"fields": {"fy": "Use the form 2026-27."}},
        )
    row = repo.insert_quarter_certificate(
        conn, workspace, user_id, body | {"amount": dec(body["amount"])}
    )
    if row is None:
        raise AppError(
            409,
            "TDS_CERTIFICATE_SET_ONCE",
            "A certificate is already recorded for this customer and quarter.",
        )
    return {
        "id": row,
        "customer_id": body["customer_id"],
        "fy": body["fy"],
        "quarter": body["quarter"],
    }


def tds_quarters(conn, workspace) -> list[dict]:
    """Customer x quarter: TDS withheld, the certificate, the difference and the status."""
    out = []
    for q in repo.tds_quarters(conn, workspace):
        status, difference = tds_quarter_status(
            q["tds_withheld"], q["certificate_amount"], q["legacy_cleared"]
        )
        out.append(q | {"status": status, "difference": difference})
    return out


def list_receipts(conn, workspace, quarters: list[dict] | None = None) -> list[dict]:
    """Receipts; a receipt's TDS reads MISMATCH when its quarter certificate differs."""
    quarters = tds_quarters(conn, workspace) if quarters is None else quarters
    mismatch = {
        (q["customer_id"], q["fy"], q["quarter"]) for q in quarters if q["status"] == "MISMATCH"
    }
    out = []
    for r in repo.list_receipts(conn, workspace):
        key = (r["customer_id"], r["tds_fy"], r["tds_quarter"])
        if r["tds_status"] == "RECEIVED" and r["quarter_certificate_no"] and key in mismatch:
            r = r | {"tds_status": "MISMATCH"}
        out.append(r)
    return out


def policy(conn, workspace) -> list[dict]:
    return [
        dict(r) | {"ecl_matrix": r["ecl_matrix"] or DEFAULT_ECL}
        for r in repo.policies(conn, workspace)
    ]


def put_policy(conn, workspace, user_id, entity_id, body: dict) -> dict:
    current = repo.lock_policy_revision(conn, workspace, entity_id)
    if current != body.get("revision"):
        raise AppError(409, "REVISION_CONFLICT", "The policy changed; reload and try again.")
    repo.upsert_policy(conn, workspace, entity_id, user_id, body)
    return {"legal_entity_id": entity_id, "revision": (current or 0) + 1}


def ecl_matrix_json(matrix: dict) -> str:
    """Validate the provision rates (fractions 0..1) and serialise them for b2b.policy."""
    try:
        if any(not (0 <= Decimal(v) <= 1) for v in matrix.values()):
            raise InvalidOperation
    except InvalidOperation as exc:
        raise AppError(
            400, "VALIDATION_ERROR", "Provision rates are fractions between 0 and 1."
        ) from exc
    return json.dumps(matrix)
