# ruff: noqa: E501
"""Tax masters (WP-31; F-M08, SCR-128): effective-dated HSN rates with maker != checker,
per-entity tax settings, LUT references and read-only compliance flags (CALC-102). Sync
functions over a SQLAlchemy session (called through run_sync). ⚠ values need CA sign-off."""

import csv
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.errors import AppError
from app.tax.domain.gst import Rate, compliance_flags, gstin_valid, india_fy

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
)


def rates(conn, workspace) -> list[Rate]:
    rows = conn.execute(
        text("""SELECT id, hsn_code, gst_rate, effective_from, effective_to, checker_id
                FROM tax.hsn_rate WHERE workspace_id = :ws"""),
        {"ws": workspace},
    ).all()
    return [Rate(str(r[0]), r[1], r[2], r[3], r[4], r[5] is not None) for r in rows]


def list_rates(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT r.id, r.hsn_code, r.description, r.gst_rate, r.effective_from, r.effective_to,
                   r.source_note, r.maker_id, r.checker_id, r.approved_at, r.revision,
                   m.display_name AS maker, c.display_name AS checker
            FROM tax.hsn_rate r
            LEFT JOIN ws."user" m ON m.id = r.maker_id LEFT JOIN ws."user" c ON c.id = r.checker_id
            WHERE r.workspace_id = :ws ORDER BY r.hsn_code, r.effective_from"""),
            {"ws": workspace},
        ).mappings()
    ]


def propose_rate(conn, workspace, user_id, body: dict) -> dict:
    try:
        with conn.begin_nested():
            row = conn.execute(
                text("""
                INSERT INTO tax.hsn_rate (workspace_id, hsn_code, description, gst_rate,
                  effective_from, effective_to, source_note, maker_id)
                VALUES (:ws, :hsn, :d, :rate, :f, :t, :note, :u) RETURNING id"""),
                {
                    "ws": workspace,
                    "hsn": body["hsn_code"],
                    "d": body.get("description"),
                    "rate": Decimal(body["gst_rate"]),
                    "f": body["effective_from"],
                    "t": body.get("effective_to"),
                    "note": body["source_note"],
                    "u": user_id,
                },
            ).scalar_one()
    except IntegrityError as exc:
        raise AppError(
            409, "HSN_RATE_OVERLAP", "Another rate for this HSN code covers part of these dates."
        ) from exc
    return {"id": row}


def approve_rate(conn, workspace, user_id, rate_id, revision: int) -> dict:
    row = conn.execute(
        text("""SELECT maker_id, checker_id, revision FROM tax.hsn_rate
                WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
        {"id": rate_id, "ws": workspace},
    ).first()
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
    conn.execute(
        text("""UPDATE tax.hsn_rate SET checker_id = :u, approved_at = now(),
                revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"u": user_id, "id": rate_id, "ws": workspace},
    )
    return {"id": rate_id, "revision": revision + 1}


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
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT e.id AS legal_entity_id, e.name, e.country, s.state_code, s.gstin, s.aato_cr,
                   s.udyam_registered, COALESCE(s.irn_required_aato_cr, 5) AS irn_required_aato_cr,
                   COALESCE(s.irn_late_aato_cr, 10) AS irn_late_aato_cr,
                   COALESCE(s.irn_report_days, 30) AS irn_report_days,
                   COALESCE(s.ewb_threshold, 50000) AS ewb_threshold,
                   COALESCE(s.tds_194q_rate, 0.001) AS tds_194q_rate, COALESCE(s.tds_threshold, 5000000) AS tds_threshold,
                   COALESCE(s.msme_payment_days, 45) AS msme_payment_days,
                   COALESCE(s.export_realisation_months, 9) AS export_realisation_months, s.revision
            FROM ws.legal_entity e
            LEFT JOIN tax.entity_setting s ON s.legal_entity_id = e.id
            WHERE e.workspace_id = :ws AND e.active ORDER BY e.name"""),
            {"ws": workspace},
        ).mappings()
    ]


def put_entity_setting(conn, workspace, user_id, entity_id, body: dict) -> dict:
    exists = conn.execute(
        text("SELECT 1 FROM ws.legal_entity WHERE id = :e AND workspace_id = :ws"),
        {"e": entity_id, "ws": workspace},
    ).first()
    if not exists:
        raise AppError(404, "NOT_FOUND", "Legal entity was not found.")
    if body.get("gstin") and not gstin_valid(body["gstin"], body.get("state_code")):
        raise AppError(422, "GSTIN_INVALID", "GSTIN format, checksum or state code is not valid.")
    current = conn.execute(
        text("SELECT revision FROM tax.entity_setting WHERE legal_entity_id = :e FOR UPDATE"),
        {"e": entity_id},
    ).scalar_one_or_none()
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
    values["msme_payment_days"] = values["msme_payment_days"] or 45
    values["export_realisation_months"] = values["export_realisation_months"] or 9
    cols = ", ".join(SETTING_KEYS)
    params = ", ".join(f":{k}" for k in SETTING_KEYS)
    updates = ", ".join(f"{k} = EXCLUDED.{k}" for k in SETTING_KEYS)
    conn.execute(
        text(f"""
        INSERT INTO tax.entity_setting (legal_entity_id, workspace_id, updated_by, {cols})
        VALUES (:e, :ws, :u, {params})
        ON CONFLICT (legal_entity_id) DO UPDATE SET {updates}, updated_by = EXCLUDED.updated_by,
          updated_at = now(), revision = tax.entity_setting.revision + 1"""),
        {"e": entity_id, "ws": workspace, "u": user_id, **values},
    )
    return {"legal_entity_id": entity_id, "revision": (current or 0) + 1}


def setting(conn, workspace, entity_id) -> dict | None:
    row = (
        conn.execute(
            text(
                "SELECT * FROM tax.entity_setting WHERE legal_entity_id = :e AND workspace_id = :ws"
            ),
            {"e": entity_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def list_luts(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""SELECT l.id, l.legal_entity_id, e.name AS entity, l.fy, l.lut_ref, l.valid_from,
                    l.valid_to, l.revision FROM tax.lut l JOIN ws.legal_entity e ON e.id = l.legal_entity_id
                    WHERE l.workspace_id = :ws ORDER BY l.fy DESC"""),
            {"ws": workspace},
        ).mappings()
    ]


def add_lut(conn, workspace, user_id, body: dict) -> dict:
    if body["valid_to"] < body["valid_from"]:
        raise AppError(422, "VALIDATION_ERROR", "Valid to must be on or after valid from.")
    fy = india_fy(body["valid_from"])
    try:
        with conn.begin_nested():
            row = conn.execute(
                text("""INSERT INTO tax.lut (workspace_id, legal_entity_id, fy, lut_ref, valid_from,
                        valid_to, created_by) VALUES (:ws, :e, :fy, :ref, :f, :t, :u) RETURNING id"""),
                {
                    "ws": workspace,
                    "e": body["legal_entity_id"],
                    "fy": fy,
                    "ref": body["lut_ref"],
                    "f": body["valid_from"],
                    "t": body["valid_to"],
                    "u": user_id,
                },
            ).scalar_one()
    except IntegrityError as exc:
        raise AppError(
            409, "LUT_EXISTS", f"A LUT for financial year {fy} is already recorded."
        ) from exc
    return {"id": row, "fy": fy}


def valid_lut(conn, workspace, entity_id, day: date):
    return conn.execute(
        text("""SELECT id FROM tax.lut WHERE workspace_id = :ws AND legal_entity_id = :e
                AND valid_from <= :d AND valid_to >= :d"""),
        {"ws": workspace, "e": entity_id, "d": day},
    ).scalar_one_or_none()


def flags(conn, workspace, as_of: date | None = None) -> list[dict]:
    """CALC-102 for posted invoices, computed on read (reminders only; nothing is generated)."""
    as_of = as_of or datetime.now(UTC).date()
    rows = conn.execute(
        text("""
        SELECT i.id, i.doc_no, i.doc_date, i.grand_total, i.currency, i.irn, i.ewb_no,
               i.legal_entity_id, c.legal_name AS customer, s.aato_cr,
               COALESCE(s.ewb_threshold, 50000) AS ewb_threshold,
               COALESCE(s.irn_required_aato_cr, 5) AS irn_req, COALESCE(s.irn_late_aato_cr, 10) AS irn_late,
               COALESCE(s.irn_report_days, 30) AS irn_days,
               ARRAY(SELECT l.hsn FROM b2b.invoice_line l WHERE l.invoice_id = i.id) AS hsn
        FROM b2b.invoice i JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN tax.entity_setting s ON s.legal_entity_id = i.legal_entity_id
        WHERE i.workspace_id = :ws AND i.status = 'posted' ORDER BY i.doc_date DESC LIMIT 500"""),
        {"ws": workspace},
    ).mappings()
    out = []
    for r in rows:
        f = compliance_flags(
            r["aato_cr"],
            r["irn"],
            r["doc_date"],
            as_of,
            r["grand_total"],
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
