# ruff: noqa: E501
"""Tax masters (WP-31; F-M08, SCR-128): effective-dated HSN rates with maker != checker,
per-entity tax settings, LUT references and read-only compliance flags (CALC-102). Sync
functions over a SQLAlchemy session (called through run_sync); SQL in repo/. ⚠ values need
CA sign-off."""

import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError

from app.errors import AppError
from app.tax.domain.gst import (
    REGIMES,
    Rate,
    VatRate,
    compliance_flags,
    gstin_valid,
    india_fy,
    resolve_vat_rate,
)
from app.tax.repo import compliance, hsn_rates, luts, vat_rates
from app.tax.repo import entity_settings as settings_repo

SEED = Path(__file__).resolve().parents[1] / "seed" / "hsn_rate_seed.csv"
SETTING_KEYS = (
    "state_code",
    "gstin",
    "aato_cr",
    "udyam_registered",
    "irn_required_aato_cr",
    "irn_late_aato_cr",
    "irn_report_days",
    "ewb_threshold",
    "tds_194q_rate",
    "tds_threshold",
    "msme_payment_days",
    "export_realisation_months",
    "tax_regime",
    "vat_number",
)


def rates(conn, workspace) -> list[Rate]:
    rows = hsn_rates.all_rates(conn, workspace)
    return [Rate(str(r[0]), r[1], r[2], r[3], r[4], r[5] is not None) for r in rows]


def list_rates(conn, workspace) -> list[dict]:
    return hsn_rates.list_rates(conn, workspace)


def propose_rate(conn, workspace, user_id, body: dict) -> dict:
    try:
        with conn.begin_nested():
            row = hsn_rates.insert(conn, workspace, user_id, body, Decimal(body["gst_rate"]))
    except IntegrityError as exc:
        raise AppError(
            409, "HSN_RATE_OVERLAP", "Another rate for this HSN code covers part of these dates."
        ) from exc
    return {"id": row}


def approve_rate(conn, workspace, user_id, rate_id, revision: int) -> dict:
    row = hsn_rates.lock(conn, workspace, rate_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Rate was not found.")
    if row.revision != revision:
        raise AppError(409, "REVISION_CONFLICT", "The rate changed; reload and try again.")
    if row.maker_id == user_id:
        raise AppError(
            403,
            "MAKER_CHECKER_VIOLATION",
            "A rate must be approved by someone other than its maker.",
        )
    if row.checker_id is not None:
        raise AppError(409, "ALREADY_APPROVED", "This rate is already approved.")
    hsn_rates.approve(conn, workspace, rate_id, user_id)
    return {"id": rate_id, "revision": revision + 1}


# ---- VAT rates (CC-002): per entity and tax code, same maker != checker rule -----------------
def vat_rates_of(conn, workspace, entity_id) -> list[VatRate]:
    rows = vat_rates.all_rates(conn, workspace, entity_id)
    return [VatRate(str(r[0]), r[1], r[2], r[3], r[4], r[5] is not None) for r in rows]


def vat_rate_on(conn, workspace, entity_id, code: str = "STD"):
    """day -> approved `code` rate valid that day (None: no approved rate), for readers that
    derive tax from tax-inclusive amounts (marketplace uploads, CALC-113 VAT_SELLER). None when
    the entity has no VAT rates at all (not a VAT entity: nothing to derive)."""
    rates = vat_rates_of(conn, workspace, entity_id)
    if not rates:
        return None

    def rate(day: date) -> Decimal | None:
        r = resolve_vat_rate(code, day, rates)
        return r.rate if r else None

    return rate


def list_vat_rates(conn, workspace) -> list[dict]:
    return vat_rates.list_rates(conn, workspace)


def propose_vat_rate(conn, workspace, user_id, body: dict) -> dict:
    if not settings_repo.entity_exists(conn, workspace, body["legal_entity_id"]):
        raise AppError(404, "NOT_FOUND", "Legal entity was not found.")
    if body.get("effective_to") is not None and body["effective_to"] < body["effective_from"]:
        raise AppError(400, "VALIDATION_ERROR", "Effective to must be on or after effective from.")
    try:
        with conn.begin_nested():
            # A later rate ends the open-ended one the day before it starts. Until a checker
            # approves the new rate, documents dated from then on have no rate (VAT null +
            # VAT_RATE_MISSING), never the old or a default rate.
            closed = vat_rates.close_open(
                conn, workspace, body["legal_entity_id"], body["code"], body["effective_from"]
            )
            row = vat_rates.insert(conn, workspace, user_id, body, Decimal(body["rate"]))
    except IntegrityError as exc:
        raise AppError(
            409,
            "VAT_RATE_OVERLAP",
            "Another rate for this tax code of the entity covers part of these dates.",
        ) from exc
    return {"id": row, "supersedes": closed}


def approve_vat_rate(conn, workspace, user_id, rate_id, revision: int) -> dict:
    row = vat_rates.lock(conn, workspace, rate_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Rate was not found.")
    if row.revision != revision:
        raise AppError(409, "REVISION_CONFLICT", "The rate changed; reload and try again.")
    if row.maker_id == user_id:
        raise AppError(
            403,
            "MAKER_CHECKER_VIOLATION",
            "A rate must be approved by someone other than its maker.",
        )
    if row.checker_id is not None:
        raise AppError(409, "ALREADY_APPROVED", "This rate is already approved.")
    vat_rates.approve(conn, workspace, rate_id, user_id)
    return {"id": rate_id, "revision": revision + 1}


def entity_regime(conn, entity_id) -> str:
    """CC-002: an entity without settings is GST_SELLER (the v0.3 default)."""
    return vat_rates.entity_regime(conn, entity_id) or "GST_SELLER"


def load_seed(conn, workspace, user_id) -> int:
    """Seed rows (⚠ UNVERIFIED, CA) become pending proposals; never usable without a checker."""
    made = 0
    with SEED.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                propose_rate(
                    conn,
                    workspace,
                    user_id,
                    row
                    | {
                        "effective_from": date.fromisoformat(row["effective_from"]),
                        "effective_to": None,
                    },
                )
                made += 1
            except AppError:
                continue  # already covered: keep the existing row
    return made


def entity_settings(conn, workspace) -> list[dict]:
    """Every legal entity with its tax settings (defaults when none are saved yet)."""
    return settings_repo.list_with_defaults(conn, workspace)


def put_entity_setting(conn, workspace, user_id, entity_id, body: dict) -> dict:
    exists = settings_repo.entity_exists(conn, workspace, entity_id)
    if not exists:
        raise AppError(404, "NOT_FOUND", "Legal entity was not found.")
    if body.get("gstin") and not gstin_valid(body["gstin"], body.get("state_code")):
        raise AppError(422, "GSTIN_INVALID", "GSTIN format, checksum or state code is not valid.")
    current = settings_repo.lock_revision(conn, entity_id)
    if current != body.get("revision"):
        raise AppError(409, "REVISION_CONFLICT", "Settings changed; reload and try again.")
    values = {k: body.get(k) for k in SETTING_KEYS}
    for key, default in (
        ("aato_cr", None),
        ("irn_required_aato_cr", "5"),
        ("irn_late_aato_cr", "10"),
        ("ewb_threshold", "50000"),
        ("tds_194q_rate", "0.001"),
        ("tds_threshold", "5000000"),
    ):
        raw = values[key] if values[key] is not None else default
        values[key] = None if raw is None else Decimal(str(raw))
    values["irn_report_days"] = values["irn_report_days"] or 30
    values["tax_regime"] = values["tax_regime"] or "GST_SELLER"
    if values["tax_regime"] not in REGIMES:
        raise AppError(400, "VALIDATION_ERROR", "Unknown tax regime.")
    values["msme_payment_days"] = values["msme_payment_days"] or 45
    values["export_realisation_months"] = values["export_realisation_months"] or 9
    settings_repo.upsert(conn, workspace, entity_id, user_id, values)
    return {"legal_entity_id": entity_id, "revision": (current or 0) + 1}


def setting(conn, workspace, entity_id) -> dict | None:
    row = settings_repo.get(conn, workspace, entity_id)
    return dict(row) if row else None


def list_luts(conn, workspace) -> list[dict]:
    return luts.list_luts(conn, workspace)


def add_lut(conn, workspace, user_id, body: dict) -> dict:
    if body["valid_to"] < body["valid_from"]:
        raise AppError(400, "VALIDATION_ERROR", "Valid to must be on or after valid from.")
    fy = india_fy(body["valid_from"])
    try:
        with conn.begin_nested():
            row = luts.insert(conn, workspace, user_id, body, fy)
    except IntegrityError as exc:
        raise AppError(
            409, "LUT_EXISTS", f"A LUT for financial year {fy} is already recorded."
        ) from exc
    return {"id": row, "fy": fy}


def valid_lut(conn, workspace, entity_id, day: date):
    return luts.valid_on(conn, workspace, entity_id, day)


def flags(conn, workspace, as_of: date | None = None) -> list[dict]:
    """CALC-102 for posted invoices, computed on read (reminders only; nothing is generated)."""
    if as_of is None:  # CALC-098 / CALC-102: the business date, not the UTC calendar date
        as_of = datetime.now(ZoneInfo(compliance.business_timezone(conn, workspace))).date()
    rows = compliance.posted_invoices(conn, workspace)
    out = []
    for r in rows:
        if r["tax_regime"] != "GST_SELLER":  # CC-002: IRN / e-way bill are Indian GST reminders
            continue
        f = compliance_flags(
            r["aato_cr"],
            r["irn"],
            r["doc_date"],
            as_of,
            r["grand_total"] * r["fx_rate"],  # consignment value in INR vs the INR threshold
            r["ewb_threshold"],
            r["ewb_no"],
            tuple(r["hsn"]),
            r["irn_req"],
            r["irn_late"],
            r["irn_days"],
        )
        raised = [k for k in ("irn_missing", "irn_late", "ewb_missing") if f[k] is True]
        if f["hsn_digits_ok"] is False:
            raised.append("hsn_digits_short")
        unknown = f["irn_required"] == "UNKNOWN"
        if raised or unknown:
            out.append(
                {
                    "invoice_id": r["id"],
                    "doc_no": r["doc_no"],
                    "doc_date": r["doc_date"],
                    "customer": r["customer"],
                    "flags": raised,
                    "aato_unknown": unknown,
                    "details": f,
                }
            )
    return out
