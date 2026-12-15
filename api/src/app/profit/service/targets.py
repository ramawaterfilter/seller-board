"""Targets & budget vs actual (WP-36, F-B15, REQ-082, SCR-131).

Monthly targets per metric x scope (consolidated / entity / channel) x version, compared with
engine actuals in the reporting currency: CALC-107 variance and, for the current month, the
CALC-045 run-rate. Targets are upserted under a revision check and never deleted; a locked
(approved) version of a fiscal year is read only (409 TARGET_VERSION_LOCKED).
"""

import calendar
import csv
import io
import re
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from uuid import UUID

from app.errors import AppError
from app.profit.domain import calcs, pnl
from app.profit.repo import read
from app.profit.service import report
from sqlalchemy import text

METRICS = {
    "sales": "Sales",
    "net_profit": "Net profit",
    "ad_spend": "Ad spend",
    "net_sales": "Net sales",
    "orders": "Orders",
    "units": "Units",
}
COUNTS = {"orders", "units"}
AT_RISK = Decimal("0.9")  # current month: run-rate below 90 % of target
Q4 = Decimal("0.0001")
PERIOD = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
CHANNEL = re.compile(r"[a-z][a-z0-9_]{1,30}")
MAX_ROWS = 5000
KEY = """workspace_id = :ws AND scope_type = :kind
  AND legal_entity_id IS NOT DISTINCT FROM CAST(:entity AS uuid)
  AND channel_code IS NOT DISTINCT FROM CAST(:channel AS text)
  AND store_id IS NULL AND salesperson_id IS NULL AND territory_id IS NULL
  AND period_grain = 'month' AND version = :version"""


# --- periods ------------------------------------------------------------------------------


def fiscal_start(conn, workspace) -> int:
    return conn.execute(
        text("SELECT fiscal_year_start_month FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
    ).scalar_one()


def fiscal_months(year: int, start: int) -> list[str]:
    return [f"{year + (start - 1 + i) // 12}-{(start - 1 + i) % 12 + 1:02d}" for i in range(12)]


def fiscal_year(period_key: str, start: int) -> int:
    year, month = map(int, period_key.split("-"))
    return year if month >= start else year - 1


def fiscal_label(year: int, start: int) -> str:
    return f"FY {year}" if start == 1 else f"FY {year}-{(year + 1) % 100:02d}"


# --- scope --------------------------------------------------------------------------------


def scope_of(entity: str | None, channel: str | None) -> dict:
    entity = "" if entity in (None, "", "consolidated") else entity
    channel = channel or ""
    try:
        entity = str(UUID(entity)) if entity else ""
    except ValueError:
        raise AppError(422, "VALIDATION_ERROR", "Entity must be a legal entity id.") from None
    if channel and not CHANNEL.fullmatch(channel):
        raise AppError(422, "VALIDATION_ERROR", "Unknown channel.")
    kind = "channel" if channel else "entity" if entity else "consolidated"
    return {"type": kind, "legal_entity_id": entity or None, "channel_code": channel or None}


def _scope_exists(conn, workspace, scope: dict) -> bool:
    if (
        scope["legal_entity_id"]
        and not conn.execute(
            text("SELECT 1 FROM ws.legal_entity WHERE id = :id AND workspace_id = :ws"),
            {"id": scope["legal_entity_id"], "ws": workspace},
        ).first()
    ):
        return False
    return not scope["channel_code"] or bool(
        conn.execute(
            text("SELECT 1 FROM ws.channel WHERE code = :c"), {"c": scope["channel_code"]}
        ).first()
    )


def _check_scope(conn, workspace, scope: dict) -> None:
    if not _scope_exists(conn, workspace, scope):
        raise AppError(404, "NOT_FOUND", "Entity or channel was not found.")


def _key(workspace, scope: dict, version: str) -> dict:
    return {
        "ws": workspace,
        "kind": scope["type"],
        "entity": scope["legal_entity_id"],
        "channel": scope["channel_code"],
        "version": version,
    }


# --- actuals and comparison ---------------------------------------------------------------


def _context(conn, workspace, user_id, scope: dict):
    entity = scope["legal_entity_id"] or "consolidated"
    return report.context(conn, workspace, user_id, entity, scope["channel_code"] or "", "", "")


def _actuals(conn, workspace, stores, currency, today: date, months: list[str]) -> dict:
    """{period_key: pnl.metrics} for months up to the current one (later months: no actual)."""
    current = today.strftime("%Y-%m")
    past = [pk for pk in months if pk <= current]
    if not stores or not past:
        return {}
    start = date.fromisoformat(f"{min(past)}-01")
    year, month = map(int, max(past).split("-"))
    end = min(date(year, month, calendar.monthrange(year, month)[1]), today)
    columns = report.by_period(
        report.build_book(conn, workspace, stores, start, end, currency), "month"
    )
    return {pk: pnl.metrics(columns.get(pk, pnl.Components())) for pk in past}


def actual_of(metric: str, m: dict | None) -> Decimal | None:
    if m is None:
        return None
    if metric in COUNTS:
        return Decimal(m[metric])
    if "FX_MISSING" in m["flags"]:
        return None  # never a silent zero
    return m["ad_cost" if metric == "ad_spend" else metric]  # ad spend: positive CALC-079 cost


def status(metric: str, period_key: str, actual, target, today: date) -> str | None:
    if actual is None or target is None:
        return None
    cap = metric == "ad_spend"  # ad spend target is a budget cap
    current = today.strftime("%Y-%m")
    if period_key < current:
        return "on_track" if (actual <= target if cap else actual >= target) else "off_track"
    if period_key == current:  # CALC-045 run-rate forecast against the target
        days = calendar.monthrange(today.year, today.month)[1]
        forecast = calcs.run_rate(actual, today.day, days)
        risky = forecast > target if cap else forecast < target * AT_RISK
        return "at_risk" if risky else "on_track"
    return None


def _target(metric: str, row: dict | None, currency: str) -> Decimal | None:
    """Comparable target: counts always; money only in the current reporting currency."""
    if row is None or (metric not in COUNTS and row["currency"] != currency):
        return None
    return row["target_value"]


def _wire(metric: str, value, currency: str):
    if value is None:
        return None
    if metric in COUNTS:  # same shape as the target cell (web contract)
        return {"count": int(value)}
    return {"amount": format(value.quantize(Q4, ROUND_HALF_EVEN), "f"), "currency": currency}


def _ratio(value) -> str | None:
    return None if value is None else format(value.quantize(Q4, ROUND_HALF_EVEN), "f")


def cell(metric, period_key, row, m, currency, today) -> dict:
    actual, target = actual_of(metric, m), _target(metric, row, currency)
    diff, pct = calcs.variance(actual, target)  # CALC-107 / GV-120
    if row is None:
        shown = None
    elif metric in COUNTS:
        shown = {"count": int(row["target_value"])}
    else:
        shown = _wire(metric, row["target_value"], row["currency"])
    return {
        "period_key": period_key,
        "target": shown,
        "target_id": str(row["id"]) if row else None,
        "revision": row["revision"] if row else None,
        "actual": _wire(metric, actual, currency),
        "variance": _wire(metric, diff, currency),
        "variance_pct": _ratio(pct),
        "status": status(metric, period_key, actual, target, today),
    }


def _targets(conn, workspace, scope, version, months) -> dict:
    rows = conn.execute(
        text(f"""SELECT id, metric_code, period_key, target_value, currency, revision
                 FROM profit.target WHERE {KEY} AND period_key = ANY(:months)"""),
        _key(workspace, scope, version) | {"months": months},
    ).mappings()
    return {(r["metric_code"], r["period_key"]): dict(r) for r in rows}


def _locked(conn, workspace, year: int, version: str) -> bool:
    return bool(
        conn.execute(
            text("""SELECT 1 FROM profit.target_lock
                    WHERE workspace_id = :ws AND fiscal_year = :y AND version = :v"""),
            {"ws": workspace, "y": str(year), "v": version},
        ).first()
    )


def _ensure_open(conn, workspace, year: int, version: str) -> None:
    if _locked(conn, workspace, year, version):
        raise AppError(409, "TARGET_VERSION_LOCKED", "This target version is locked.")


# --- reads --------------------------------------------------------------------------------


def grid(conn, workspace, user_id, year: int | None, version: str, entity, channel) -> dict:
    start = fiscal_start(conn, workspace)
    scope = scope_of(entity, channel)
    stores, currency, today = _context(conn, workspace, user_id, scope)
    year = year or fiscal_year(today.strftime("%Y-%m"), start)
    months = fiscal_months(year, start)
    actuals = _actuals(conn, workspace, stores, currency, today, months)
    targets = _targets(conn, workspace, scope, version, months)
    return {
        "year": str(year),
        "label": fiscal_label(year, start),
        "version": version,
        "locked": _locked(conn, workspace, year, version),
        "currency": currency,
        "months": months,
        "rows": [
            {
                "metric": metric,
                "label": name,
                "scope": scope,
                "months": [
                    cell(metric, pk, targets.get((metric, pk)), actuals.get(pk), currency, today)
                    for pk in months
                ],
            }
            for metric, name in METRICS.items()
        ],
    }


def progress(conn, workspace, user_id, version: str, entity, channel) -> dict:
    scope = scope_of(entity, channel)
    stores, currency, today = _context(conn, workspace, user_id, scope)
    pk = today.strftime("%Y-%m")
    m = _actuals(conn, workspace, stores, currency, today, [pk]).get(pk)
    targets = _targets(conn, workspace, scope, version, [pk])
    items = []
    for metric in METRICS:
        row = targets.get((metric, pk))
        c = cell(metric, pk, row, m, currency, today)
        ratio = calcs.ratio(actual_of(metric, m), _target(metric, row, currency))
        items.append(
            {
                "metric": metric,
                "target": c["target"],
                "actual": c["actual"],
                "progress": _ratio(ratio),
                "status": c["status"],
            }
        )
    return {"period_key": pk, "currency": currency, "items": items}


# --- writes -------------------------------------------------------------------------------


def parse_value(raw: str, metric: str) -> Decimal | None:
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0 or value >= Decimal(10) ** 14:
        return None
    if value.as_tuple().exponent < -4 or (metric in COUNTS and value != value.to_integral_value()):
        return None
    return value


def _insert(conn, workspace, user_id, scope, metric, pk, version, value, currency) -> int:
    return conn.execute(
        text("""INSERT INTO profit.target(workspace_id, scope_type, legal_entity_id, channel_code,
                  metric_code, period_grain, period_key, version, target_value, currency,
                  created_by)
                VALUES (:ws, :kind, :entity, :channel, :metric, 'month', :pk, :version, :value,
                        :currency, :user)
                ON CONFLICT DO NOTHING"""),
        _key(workspace, scope, version)
        | {
            "metric": metric,
            "pk": pk,
            "value": value,
            "currency": None if metric in COUNTS else currency,
            "user": user_id,
        },
    ).rowcount


def _upsert(conn, workspace, user_id, scope, metric, pk, version, value, currency, revision, check):
    """An existing row needs its current revision (409 otherwise) unless check is False: the
    import path, where the file's value wins."""
    params = _key(workspace, scope, version) | {"metric": metric, "pk": pk}
    row = conn.execute(
        text(f"""SELECT id, revision FROM profit.target
                 WHERE {KEY} AND metric_code = :metric AND period_key = :pk FOR UPDATE"""),
        params,
    ).first()
    if row is None:
        if not _insert(conn, workspace, user_id, scope, metric, pk, version, value, currency):
            raise AppError(409, "REVISION_CONFLICT", "The target changed; reload and try again.")
        return
    if check and row.revision != revision:
        raise AppError(409, "REVISION_CONFLICT", "The target changed; reload and try again.")
    conn.execute(
        text("""UPDATE profit.target SET target_value = :value, currency = :currency,
                  updated_at = now(), revision = revision + 1 WHERE id = :id"""),
        {"id": row.id, "value": value, "currency": None if metric in COUNTS else currency},
    )


def put(conn, workspace, user_id, body: dict) -> dict:
    scope = scope_of(body["legal_entity_id"], body["channel_code"])
    if scope["type"] != body["scope_type"]:
        raise AppError(422, "VALIDATION_ERROR", "scope_type does not match the entity / channel.")
    metric, pk, version = body["metric_code"], body["period_key"], body["version"]
    value = parse_value(body["target_value"], metric)
    if value is None:
        raise AppError(422, "VALIDATION_ERROR", "Target must be a number >= 0 (counts whole).")
    _check_scope(conn, workspace, scope)
    _ensure_open(conn, workspace, fiscal_year(pk, fiscal_start(conn, workspace)), version)
    stores, currency, today = _context(conn, workspace, user_id, scope)
    _upsert(
        conn,
        workspace,
        user_id,
        scope,
        metric,
        pk,
        version,
        value,
        currency,
        body["revision"],
        True,
    )
    m = _actuals(conn, workspace, stores, currency, today, [pk]).get(pk)
    row = _targets(conn, workspace, scope, version, [pk])[(metric, pk)]
    return cell(metric, pk, row, m, currency, today)


def import_csv(conn, workspace, user_id, content: str, version: str, validate_only: bool) -> dict:
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
    if reader.fieldnames is None or {"metric", "period_key", "target"} - set(reader.fieldnames):
        raise AppError(422, "IMPORT_COLUMNS", "Columns must include metric, period_key, target.")
    start = fiscal_start(conn, workspace)
    currency = read.workspace_settings(conn, workspace)["reporting_currency"]
    problems, good, rows = [], [], 0
    for n, raw in enumerate(reader, start=2):
        rows += 1
        if rows > MAX_ROWS:
            raise AppError(422, "IMPORT_TOO_LARGE", "At most 5,000 rows per file.")
        row = {k: (raw.get(k) or "").strip() for k in ("metric", "period_key", "target")}
        row |= {k: (raw.get(k) or "").strip() for k in ("entity_id", "channel")}
        before = len(problems)

        def bad(field, code, message, n=n):
            problems.append({"row": n, "field": field, "code": code, "message": message})

        if any(v[:1] in ("=", "+", "@") for v in row.values() if v):
            bad("*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
            continue
        metric = row["metric"]
        if metric not in METRICS:
            bad("metric", "INVALID_METRIC", f"Metric must be one of {', '.join(METRICS)}.")
        if not PERIOD.fullmatch(row["period_key"]):
            bad("period_key", "INVALID_PERIOD", "Use YYYY-MM.")
        elif _locked(conn, workspace, fiscal_year(row["period_key"], start), version):
            bad("period_key", "TARGET_VERSION_LOCKED", "This target version is locked.")
        value = parse_value(row["target"], metric)
        if value is None:
            bad("target", "INVALID_TARGET", "Target must be a number >= 0 (counts whole).")
        try:
            scope = scope_of(row["entity_id"], row["channel"])
            if not _scope_exists(conn, workspace, scope):
                bad("entity_id", "UNKNOWN_SCOPE", "Entity or channel was not found.")
        except AppError:
            bad("entity_id", "UNKNOWN_SCOPE", "Entity or channel was not found.")
        if len(problems) == before:
            good.append((scope, metric, row["period_key"], value))
    applied = 0
    if not validate_only and not problems:  # all or nothing
        for scope, metric, pk, value in good:
            _upsert(
                conn, workspace, user_id, scope, metric, pk, version, value, currency, None, False
            )
            applied += 1
    return {"rows": rows, "problems": problems, "applied": applied}


def copy_last_year(conn, workspace, user_id, year, version, uplift: Decimal, entity, channel):
    """Last fiscal year's actuals x (1 + uplift) for months without a target (never overwrites).
    Negative or unknown actuals (e.g. a loss, missing COGS) create no target."""
    start = fiscal_start(conn, workspace)
    scope = scope_of(entity, channel)
    _check_scope(conn, workspace, scope)
    _ensure_open(conn, workspace, year, version)
    stores, currency, today = _context(conn, workspace, user_id, scope)
    last = fiscal_months(year - 1, start)
    actuals = _actuals(conn, workspace, stores, currency, today, last)
    created = 0
    for prev, pk in zip(last, fiscal_months(year, start), strict=True):
        for metric in METRICS:
            base = actual_of(metric, actuals.get(prev))
            if base is None or base < 0:
                continue
            quantum = Decimal(1) if metric in COUNTS else Q4  # storage boundary
            value = (base * (1 + uplift)).quantize(quantum, ROUND_HALF_EVEN)
            created += _insert(
                conn, workspace, user_id, scope, metric, pk, version, value, currency
            )
    return {"created": created}


def lock(conn, workspace, user_id, year: int, version: str) -> dict:
    conn.execute(
        text("""INSERT INTO profit.target_lock(workspace_id, fiscal_year, version, locked_by)
                VALUES (:ws, :y, :v, :u) ON CONFLICT DO NOTHING"""),
        {"ws": workspace, "y": str(year), "v": version, "u": user_id},
    )
    return {"locked": True}
