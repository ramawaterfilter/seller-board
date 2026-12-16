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

from fastapi.encoders import jsonable_encoder

from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.domain import pnl
from app.profit.service import report
from app.reporting.domain import parallel_run as dom
from app.reporting.repo import parallel_run as repo


def _summary(conn, run_id) -> dict:
    return dict(repo.summary(conn, run_id))


def _run(conn, workspace, run_id) -> dict:
    row = repo.get(conn, workspace, run_id)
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
    rows = repo.list_runs(conn, workspace)
    return [dict(r) | {"summary": _summary(conn, r["id"])} for r in rows]


def get_run(conn, workspace, run_id) -> dict:
    run = _run(conn, workspace, run_id)
    imports = repo.imports(conn, run_id)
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
    return repo.insert_run(
        conn,
        {
            "ws": workspace,
            "store": body["store_id"],
            "name": body["name"],
            "starts": body["starts_on"],
            "ends": body["ends_on"],
            "profile": body["settings_profile"],
            "user": user_id,
        },
    )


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
    existing = repo.import_by_sha(conn, run_id, sha)
    if existing:
        return {"import": shown | {"id": existing}, "already_applied": True, "compared": 0}
    row = repo.insert_import(
        conn,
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
    shown |= {"id": row["id"], "imported_at": row["imported_at"]}
    if problems:  # a rejected file is kept as evidence; its values are not used
        return {"import": shown, "already_applied": False, "compared": 0}
    for key, metric, amount in parsed.values:
        repo.insert_value(
            conn,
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
        (r["metric_code"], r["grain"]): dict(r) for r in repo.saved_tolerances(conn, workspace)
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
    repo.upsert_tolerance(
        conn,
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
    theirs = repo.latest_values(conn, run_id)
    if not theirs:
        return 0
    store = _visible_store(conn, workspace, user_id, run["store_id"])
    ours = _ours(conn, workspace, store, run["starts_on"], run["ends_on"])
    tol = _tolerance_for(tolerances(conn, workspace), run["currency"])
    previous = {
        (r["grain"], r["grain_key"], r["metric_code"]): r
        for r in repo.latest_explanations(conn, run_id)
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
        repo.insert_result(
            conn,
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
    rows = repo.latest_outcomes(conn, run["id"])
    return dom.exit_criteria(
        [dict(r) for r in rows],
        run["starts_on"],
        run["ends_on"],
        report.today_in(run["timezone"]),
        run["settings_profile"],
    )


def _refresh_status(conn, run_id) -> None:
    repo.mark_running(conn, run_id)


def results(conn, workspace, run_id, grain: str, status: str) -> list[dict]:
    _run(conn, workspace, run_id)
    rows = repo.results(conn, run_id, grain, status, list(dom.METRICS))
    return [dict(r) for r in rows]


def explain(conn, workspace, user_id, run_id, result_id: int, body: dict) -> dict:
    _run(conn, workspace, run_id)
    row = repo.explain(
        conn,
        {
            "eb": body["explained_by"],
            "ex": body["explanation"],
            "user": user_id,
            "id": result_id,
            "run": run_id,
        },
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Result was not found in the latest comparison.")
    return next(
        r for r in results(conn, workspace, run_id, _grain_of(conn, row), "all") if r["id"] == row
    )


def _grain_of(conn, result_id) -> str:
    return repo.grain_of(conn, result_id)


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
    repo.mark_passed(conn, run_id, user_id, _json(criteria))


async def read(db, workspace, fn):
    """Run a sync use case above in one read transaction."""
    async with db.transaction(workspace) as session:
        return await session.run_sync(fn)


async def write(db, workspace, actor, trace_id, fn, action, entity_id, after=None):
    """Run a sync use case and append platform.audit_log in the same transaction."""
    async with db.transaction(workspace) as session:
        out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action=action,
            trace_id=trace_id,
            entity_type="parallel_run",
            entity_id=str(entity_id or out),
            after=jsonable_encoder(after) if after else None,
        )
    return out
