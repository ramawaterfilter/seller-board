# ruff: noqa: E501
"""Parallel run vs Sellerboard exports (WP-34, F-B16, REQ-083, CALC-051; spec §3.10).

Finance uploads exports downloaded by hand from the Sellerboard UI; they are parsed by the pure
domain module and compared with this app's compat P&L for the run's store, in the store's own
currency (no FX). Results are appended per comparison (evidence); the latest set is current and
explanations carry forward while both sides are unchanged. Sign-off needs a second person."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text

from app.errors import AppError
from app.profit.domain import pnl
from app.profit.service import report
from app.reporting.domain import parallel_run as dom

RUN_COLUMNS = """r.id, r.store_id, s.name AS store_name, s.currency, s.timezone, r.name, r.starts_on,
  r.ends_on, r.settings_profile, r.status, r.exit_criteria, r.created_by, cu.email AS created_by_email,
  su.email AS signed_off_by_email, r.signed_off_at, r.revision"""
RUN_FROM = """rep.parallel_run r JOIN ws.store s ON s.id = r.store_id
  JOIN ws."user" cu ON cu.id = r.created_by LEFT JOIN ws."user" su ON su.id = r.signed_off_by"""
LATEST = """r.parallel_run_id = :run AND r.run_at = (SELECT max(run_at) FROM rep.parallel_run_result
  WHERE parallel_run_id = :run)"""


def _summary(conn, run_id) -> dict:
    row = (
        conn.execute(
            text(f"""
            SELECT (SELECT count(*) FROM rep.parallel_run_import WHERE parallel_run_id = :run) AS imports,
              count(r.id) AS results, count(*) FILTER (WHERE r.within_tolerance) AS within,
              count(*) FILTER (WHERE NOT r.within_tolerance) AS out_of_tolerance,
              count(*) FILTER (WHERE NOT r.within_tolerance AND (r.explained_by IS NULL OR r.reviewed_at IS NULL)) AS unexplained
            FROM rep.parallel_run_result r WHERE {LATEST}"""),
            {"run": run_id},
        )
        .mappings()
        .one()
    )
    return dict(row)


def _run(conn, workspace, run_id) -> dict:
    row = (
        conn.execute(
            text(f"SELECT {RUN_COLUMNS} FROM {RUN_FROM} WHERE r.id = :id AND r.workspace_id = :ws"),
            {"id": run_id, "ws": workspace},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Parallel run was not found.")
    return dict(row)


def _visible_store(conn, workspace, user_id, store_id) -> dict:
    """The store as the profit engine sees it for this user (scope rules apply: 404 if hidden)."""
    stores, _, _ = report.context(conn, workspace, user_id, "", "", str(store_id), "")
    if not stores:
        raise AppError(404, "NOT_FOUND", "Store was not found.")
    return stores[0]


def list_runs(conn, workspace) -> list[dict]:
    rows = conn.execute(
        text(
            f"SELECT {RUN_COLUMNS} FROM {RUN_FROM} WHERE r.workspace_id = :ws ORDER BY r.created_at DESC"
        ),
        {"ws": workspace},
    ).mappings()
    return [dict(r) | {"summary": _summary(conn, r["id"])} for r in rows]


def get_run(conn, workspace, run_id) -> dict:
    run = _run(conn, workspace, run_id)
    imports = conn.execute(
        text("""SELECT id, file_name, export_kind, period_from, period_to, row_count, status, errors,
                       ignored_columns, imported_at FROM rep.parallel_run_import
                WHERE parallel_run_id = :run ORDER BY imported_at DESC"""),
        {"run": run_id},
    ).mappings()
    criteria = _criteria(conn, run)
    return run | {
        "summary": _summary(conn, run_id),
        "exit_criteria": criteria,
        "imports": [dict(i) for i in imports],
    }


def create_run(conn, workspace, user_id, body: dict) -> UUID:
    store = _visible_store(conn, workspace, user_id, body["store_id"])
    if store["channel"] == "b2b":
        raise AppError(422, "PARALLEL_RUN_B2B", "B2B has no Sellerboard counterpart.")
    if body["ends_on"] < body["starts_on"] or (body["ends_on"] - body["starts_on"]).days > 366:
        raise AppError(422, "VALIDATION_ERROR", "A run covers 1 to 367 days.")
    return conn.execute(
        text("""INSERT INTO rep.parallel_run(workspace_id, store_id, name, starts_on, ends_on, settings_profile, created_by)
                VALUES (:ws, :store, :name, :starts, :ends, :profile, :user) RETURNING id"""),
        {
            "ws": workspace,
            "store": body["store_id"],
            "name": body["name"],
            "starts": body["starts_on"],
            "ends": body["ends_on"],
            "profile": body["settings_profile"],
            "user": user_id,
        },
    ).scalar_one()


def import_export(conn, workspace, user_id, run_id, body: dict) -> dict:
    run = _run(conn, workspace, run_id)
    if run["status"] in ("passed", "aborted"):
        raise AppError(409, "PARALLEL_RUN_CLOSED", "This run is closed.")
    parsed = dom.parse_export(body["content"], body["export_kind"])
    sha = hashlib.sha256(body["content"].encode("utf-8")).hexdigest()
    problems = [p.__dict__ for p in parsed.problems]
    shown = {
        "id": None,
        "file_name": body["file_name"],
        "export_kind": body["export_kind"],
        "period_from": parsed.period_from,
        "period_to": parsed.period_to,
        "row_count": parsed.row_count,
        "status": "rejected" if problems else "parsed",
        "errors": problems,
        "ignored_columns": parsed.ignored_columns,
        "imported_at": None,
    }
    if body["validate_only"]:
        return {"import": shown, "already_applied": False, "compared": 0}
    existing = conn.execute(
        text(
            "SELECT id FROM rep.parallel_run_import WHERE parallel_run_id = :run AND file_sha256 = :sha"
        ),
        {"run": run_id, "sha": sha},
    ).scalar_one_or_none()
    if existing:
        return {"import": shown | {"id": existing}, "already_applied": True, "compared": 0}
    row = (
        conn.execute(
            text("""INSERT INTO rep.parallel_run_import(workspace_id, parallel_run_id, file_name, file_sha256,
                      export_kind, period_from, period_to, row_count, status, errors, ignored_columns, imported_by)
                    VALUES (:ws, :run, :name, :sha, :kind, :pf, :pt, :rows, :status,
                            CAST(:errors AS jsonb), CAST(:ignored AS jsonb), :user)
                    RETURNING id, imported_at"""),
            {
                "ws": workspace,
                "run": run_id,
                "name": body["file_name"],
                "sha": sha,
                "kind": body["export_kind"],
                "pf": parsed.period_from,
                "pt": parsed.period_to,
                "rows": parsed.row_count,
                "status": shown["status"],
                "errors": _json(problems),
                "ignored": _json(parsed.ignored_columns),
                "user": user_id,
            },
        )
        .mappings()
        .one()
    )
    shown |= {"id": row["id"], "imported_at": row["imported_at"]}
    if problems:  # a rejected file is kept as evidence; its values are not used
        return {"import": shown, "already_applied": False, "compared": 0}
    for key, metric, amount in parsed.values:
        conn.execute(
            text("""INSERT INTO rep.parallel_run_value(workspace_id, import_id, grain, grain_key, metric_code, amount, currency)
                    VALUES (:ws, :imp, :grain, :key, :metric, :amount, :ccy)"""),
            {
                "ws": workspace,
                "imp": row["id"],
                "grain": parsed.grain,
                "key": key,
                "metric": metric,
                "amount": amount,
                "ccy": None if metric in dom.COUNT_METRICS else run["currency"],
            },
        )
    return {
        "import": shown,
        "already_applied": False,
        "compared": compare_run(conn, workspace, user_id, run_id),
    }


def _json(value) -> str:
    return json.dumps(value, default=str)


def tolerances(conn, workspace) -> list[dict]:
    saved = {
        (r["metric_code"], r["grain"]): dict(r)
        for r in conn.execute(
            text("""SELECT metric_code, grain, abs_tolerance, pct_tolerance, currency, revision
                    FROM rep.parallel_run_tolerance WHERE workspace_id = :ws"""),
            {"ws": workspace},
        ).mappings()
    }
    out = []
    for grain in ("day", "month"):
        for metric in dom.METRICS:
            if (metric, grain) in saved:
                out.append(saved[(metric, grain)] | {"source": "workspace"})
            else:
                abs_tol, pct = dom.default_tolerance(metric, grain)
                out.append(
                    {
                        "metric_code": metric,
                        "grain": grain,
                        "abs_tolerance": abs_tol,
                        "pct_tolerance": pct,
                        "currency": None if metric in dom.COUNT_METRICS else "INR",
                        "source": "default",
                    }
                )
    return out


def set_tolerance(conn, workspace, user_id, body: dict) -> dict:
    if body["metric_code"] not in dom.METRICS:
        raise AppError(422, "VALIDATION_ERROR", "Unknown metric.")
    conn.execute(
        text("""INSERT INTO rep.parallel_run_tolerance(workspace_id, metric_code, grain, abs_tolerance, pct_tolerance, currency, updated_by)
                VALUES (:ws, :metric, :grain, :abs, :pct, :ccy, :user)
                ON CONFLICT (workspace_id, metric_code, grain) DO UPDATE SET abs_tolerance = EXCLUDED.abs_tolerance,
                  pct_tolerance = EXCLUDED.pct_tolerance, currency = EXCLUDED.currency, updated_by = EXCLUDED.updated_by,
                  updated_at = now(), revision = rep.parallel_run_tolerance.revision + 1"""),
        {
            "ws": workspace,
            "metric": body["metric_code"],
            "grain": body["grain"],
            "abs": Decimal(body["abs_tolerance"]),
            "pct": Decimal(body["pct_tolerance"]),
            "ccy": body.get("currency"),
            "user": user_id,
        },
    )
    return next(
        t
        for t in tolerances(conn, workspace)
        if (t["metric_code"], t["grain"]) == (body["metric_code"], body["grain"])
    )


def _tolerance_for(table: list[dict], currency: str):
    """(metric, grain) -> (abs, pct) in the run's currency. A rupee default does not transfer to
    another currency.
    ponytail: non-INR stores get abs 1.00 (the SCR-114 'reconciled within one unit' rule) plus the
    default %; set workspace tolerances per currency if that is too tight."""
    out = {}
    for t in table:
        abs_tol, pct = Decimal(t["abs_tolerance"]), Decimal(t["pct_tolerance"])
        if t["currency"] not in (None, currency):
            abs_tol = Decimal(1) if t["source"] == "default" else Decimal(0)
        out[(t["metric_code"], t["grain"])] = (abs_tol, pct)
    return out


def _ours(conn, workspace, store: dict, start: date, end: date) -> dict:
    """Our compat P&L per day and month for one store, in its own currency (CALC-050/051)."""
    book = report.build_book(conn, workspace, [store], start, end, store["currency"])
    out: dict[tuple[str, str], dict] = {}
    for grain in ("day", "month"):
        for key, c in report.by_period(book, grain).items():
            lines = pnl.compat_lines(c)
            out[(grain, key)] = {
                "orders": Decimal(c.orders),
                "units": Decimal(c.units),
                **{m: lines.get(m) for m in dom.METRICS if m not in dom.COUNT_METRICS},
            }
    return out


def compare_run(conn, workspace, user_id, run_id) -> int:
    run = _run(conn, workspace, run_id)
    theirs = conn.execute(
        text("""SELECT DISTINCT ON (v.grain, v.grain_key, v.metric_code) v.grain, v.grain_key, v.metric_code, v.amount
                FROM rep.parallel_run_value v JOIN rep.parallel_run_import i ON i.id = v.import_id
                WHERE i.parallel_run_id = :run AND i.status = 'parsed'
                ORDER BY v.grain, v.grain_key, v.metric_code, i.imported_at DESC"""),
        {"run": run_id},
    ).all()
    if not theirs:
        return 0
    store = _visible_store(conn, workspace, user_id, run["store_id"])
    ours = _ours(conn, workspace, store, run["starts_on"], run["ends_on"])
    tol = _tolerance_for(tolerances(conn, workspace), run["currency"])
    previous = {
        (r["grain"], r["grain_key"], r["metric_code"]): r
        for r in conn.execute(
            text(f"""SELECT r.grain, r.grain_key, r.metric_code, r.ours, r.theirs, r.explained_by,
                            r.explanation, r.reviewed_by, r.reviewed_at
                     FROM rep.parallel_run_result r WHERE {LATEST}"""),
            {"run": run_id},
        ).mappings()
    }
    zero = pnl.compat_lines(pnl.Components()) | {"orders": Decimal(0), "units": Decimal(0)}
    count = 0
    for grain, key, metric, amount in theirs:
        if not _in_run(grain, key, run["starts_on"], run["ends_on"]):
            continue  # outside the run window: kept as evidence, not compared
        # A period with no ledger rows had no sales: a real zero, unlike missing COGS (None).
        mine = ours.get((grain, key), zero).get(metric)
        diff, pct, within = dom.compare(mine, amount, *tol[(metric, grain)])
        old = previous.get((grain, key, metric))
        keep = old and old["ours"] == mine and old["theirs"] == amount
        conn.execute(
            text("""INSERT INTO rep.parallel_run_result(workspace_id, parallel_run_id, grain, grain_key, metric_code,
                      ours, theirs, diff, diff_pct, currency, within_tolerance, explained_by, explanation, reviewed_by, reviewed_at)
                    VALUES (:ws, :run, :grain, :key, :metric, :ours, :theirs, :diff, :pct, :ccy, :within,
                            :eb, :ex, :rb, :ra)"""),
            {
                "ws": workspace,
                "run": run_id,
                "grain": grain,
                "key": key,
                "metric": metric,
                "ours": mine,
                "theirs": amount,
                "diff": diff,
                "pct": pct,
                "ccy": None if metric in dom.COUNT_METRICS else run["currency"],
                "within": within,
                "eb": old["explained_by"] if keep else None,
                "ex": old["explanation"] if keep else None,
                "rb": old["reviewed_by"] if keep else None,
                "ra": old["reviewed_at"] if keep else None,
            },
        )
        count += 1
    _refresh_status(conn, run_id)
    return count


def _in_run(grain: str, key: str, start: date, end: date) -> bool:
    if grain == "day":
        return start.isoformat() <= key <= end.isoformat()
    return start.strftime("%Y-%m") <= key <= end.strftime("%Y-%m")


def _criteria(conn, run: dict) -> dict:
    rows = conn.execute(
        text(f"""SELECT r.grain, r.grain_key, r.metric_code, r.within_tolerance, r.explained_by, r.reviewed_at
                 FROM rep.parallel_run_result r WHERE {LATEST}"""),
        {"run": run["id"]},
    ).mappings()
    return dom.exit_criteria(
        [dict(r) for r in rows],
        run["starts_on"],
        run["ends_on"],
        report.today_in(run["timezone"]),
        run["settings_profile"],
    )


def _refresh_status(conn, run_id) -> None:
    conn.execute(
        text("""UPDATE rep.parallel_run SET status = 'running', revision = revision + 1
                WHERE id = :run AND status IN ('planned', 'failed')"""),
        {"run": run_id},
    )


def results(conn, workspace, run_id, grain: str, status: str) -> list[dict]:
    _run(conn, workspace, run_id)
    where = {
        "all": "",
        "out": "AND NOT r.within_tolerance",
        "unexplained": "AND NOT r.within_tolerance AND (r.explained_by IS NULL OR r.reviewed_at IS NULL)",
    }[status]
    rows = conn.execute(
        text(f"""SELECT r.id, r.grain, r.grain_key, r.metric_code, r.ours, r.theirs, r.diff, r.diff_pct,
                        r.currency, r.within_tolerance, r.explained_by, r.explanation, u.email AS reviewed_by_email,
                        r.reviewed_at
                 FROM rep.parallel_run_result r LEFT JOIN ws."user" u ON u.id = r.reviewed_by
                 WHERE {LATEST} AND r.grain = :grain {where}
                 ORDER BY r.grain_key, array_position(CAST(:order AS text[]), r.metric_code)"""),
        {"run": run_id, "grain": grain, "order": list(dom.METRICS)},
    ).mappings()
    return [dict(r) for r in rows]


def explain(conn, workspace, user_id, run_id, result_id: int, body: dict) -> dict:
    _run(conn, workspace, run_id)
    row = conn.execute(
        text(f"""UPDATE rep.parallel_run_result r SET explained_by = :eb, explanation = :ex,
                   reviewed_by = :user, reviewed_at = now()
                 WHERE r.id = :id AND {LATEST} RETURNING r.id"""),
        {
            "eb": body["explained_by"],
            "ex": body["explanation"],
            "user": user_id,
            "id": result_id,
            "run": run_id,
        },
    ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "NOT_FOUND", "Result was not found in the latest comparison.")
    return next(
        r for r in results(conn, workspace, run_id, _grain_of(conn, row), "all") if r["id"] == row
    )


def _grain_of(conn, result_id) -> str:
    return conn.execute(
        text("SELECT grain FROM rep.parallel_run_result WHERE id = :id"), {"id": result_id}
    ).scalar_one()


def sign_off(conn, workspace, user_id, run_id, revision: int) -> None:
    run = _run(conn, workspace, run_id)
    if run["created_by"] == user_id:
        raise AppError(
            403,
            "SECOND_PERSON_REQUIRED",
            "A different person from the run's creator must sign off.",
        )
    if run["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "The run changed. Refresh before signing off.")
    if run["status"] != "running":
        raise AppError(409, "PARALLEL_RUN_CLOSED", "Only a running parallel run can be signed off.")
    criteria = _criteria(conn, run)
    if not criteria["met"]:
        failed = [c["label"] for c in criteria["checks"] if not c["passed"]]
        raise AppError(
            422,
            "EXIT_CRITERIA_NOT_MET",
            "Exit criteria are not met: " + "; ".join(failed),
        )
    conn.execute(
        text("""UPDATE rep.parallel_run SET status = 'passed', signed_off_by = :user, signed_off_at = now(),
                  exit_criteria = CAST(:criteria AS jsonb), revision = revision + 1 WHERE id = :run"""),
        {"user": user_id, "run": run_id, "criteria": _json(criteria)},
    )
