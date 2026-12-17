"""Period close (WP-07; REQ-174, F-D09; CALC-024, GV-025; spec §4.3). Workspace-level months:
list (with late postings and their lineage), materialize, close (close_hash of every active
store's month totals), reopen (finance.period.reopen, latest closed month only, audited) and
drift (CLOSED_PERIOD_DRIFT when the recomputed hash differs). Writes are revision-checked."""

from datetime import UTC, datetime

from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.service import close as totals
from app.workspace.domain import periods as rules
from app.workspace.repo import periods as repo

DRIFT = "CLOSED_PERIOD_DRIFT"


def _out(row: dict) -> dict:
    return {**row, "id": str(row["id"]), "closed_by": row["closed_by"] and str(row["closed_by"])}


def _lineage(late: list[dict]) -> list[dict]:
    """Late postings per posted month and original month, with ORIGINAL:<month> lineage."""
    groups: dict[tuple, dict] = {}
    for r in late:
        key = (r["posted_period_key"], r["original_period_key"])
        group = groups.setdefault(
            key,
            {
                "posted_period_key": key[0],
                "original_period_key": key[1],
                "lineage": f"ORIGINAL:{key[1]}",
                "orders": 0,
                "refunds": 0,
                "fees": 0,
            },
        )
        group[r["kind"]] += int(r["n"])
    return list(groups.values())


def closed_months(conn, workspace) -> list[str]:
    """Closed month keys, ascending (closed-period guards of other contexts)."""
    return repo.closed_keys(conn, workspace)


def _hash(conn, workspace, key: str) -> str:
    """close_hash of the month: every active store's totals (spec §3.2 ws.period)."""
    start, end = rules.first_day(key), rules.last_day(key)
    return rules.close_hash(totals.month_totals(conn, workspace, start, end))


async def list_periods(db, workspace) -> dict:
    def read(conn):
        rows = repo.list_for(conn, workspace)
        since = min((r["closed_at"] for r in rows if r["is_closed"]), default=None)
        return rows, totals.late_postings(conn, workspace, since)

    async with db.transaction(workspace) as session:
        rows, late = await session.run_sync(read)
    return {"periods": [_out(r) for r in rows], "late_postings": _lineage(late)}


async def create(db, workspace, actor, trace_id, key: str) -> dict:
    if not rules.KEY.fullmatch(key or ""):
        raise AppError(400, "VALIDATION_ERROR", "Period key must look like 2026-07.")

    def insert(conn):
        tz, _ = repo.timezones(conn, workspace)
        starts, ends = rules.bounds(key, tz)
        return repo.insert(conn, {"ws": workspace, "key": key, "starts": starts, "ends": ends})

    async with db.transaction(workspace) as session:
        row, created = await session.run_sync(insert)
        if created:
            await append_audit(
                session,
                workspace_id=workspace,
                actor_user_id=actor,
                action="period.created",
                trace_id=trace_id,
                entity_type="period",
                entity_id=str(row["id"]),
                after={"period_key": key},
            )
    return _out(row)


def _locked(conn, workspace, period_id, revision: int) -> dict:
    row = repo.lock(conn, workspace, period_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Period was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "The period changed; reload and try again.")
    return row


async def close(db, workspace, actor, trace_id, period_id, revision: int) -> dict:
    def run(conn):
        row = _locked(conn, workspace, period_id, revision)
        if row["is_closed"]:
            raise AppError(409, "INVALID_STATE_TRANSITION", "The period is already closed.")
        key = row["period_key"]
        own, stores = repo.timezones(conn, workspace)
        if not rules.ended(key, [own, *stores], datetime.now(UTC)):
            raise AppError(422, "PERIOD_NOT_ENDED", f"{key} has not ended in every store yet.")
        # ponytail: a sync transaction that commits after this close with rows created before it
        # still lands in the month; the drift check reports it.
        return repo.close(conn, workspace, period_id, actor, _hash(conn, workspace, key))

    async with db.transaction(workspace) as session:
        row = await session.run_sync(run)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="period.closed",
            trace_id=trace_id,
            entity_type="period",
            entity_id=str(period_id),
            after={"period_key": row["period_key"], "close_hash": row["close_hash"]},
        )
    return _out(row)


async def reopen(db, workspace, actor, trace_id, period_id, revision: int) -> dict:
    def run(conn):
        row = _locked(conn, workspace, period_id, revision)
        if not row["is_closed"]:
            raise AppError(409, "INVALID_STATE_TRANSITION", "The period is not closed.")
        later = repo.later_closed(conn, workspace, row["period_key"])
        if later:
            # Reopening would move this month's late postings out of a closed later month.
            raise AppError(
                422,
                "LATER_PERIOD_CLOSED",
                f"Reopen {later} first; only the latest closed month can be reopened.",
                {"later_period": later},
            )
        return row, repo.reopen(conn, workspace, period_id)

    async with db.transaction(workspace) as session:
        before, row = await session.run_sync(run)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="period.reopened",
            trace_id=trace_id,
            entity_type="period",
            entity_id=str(period_id),
            before={
                "period_key": before["period_key"],
                "close_hash": before["close_hash"],
                "closed_at": before["closed_at"].isoformat(),
                "closed_by": str(before["closed_by"]),
            },
            after={"is_closed": False},
        )
    return _out(row)


def drift_of(conn, workspace, row: dict) -> dict:
    current = _hash(conn, workspace, row["period_key"]) if row["is_closed"] else None
    drifted = row["is_closed"] and current != row["close_hash"]
    return {
        "period_key": row["period_key"],
        "is_closed": row["is_closed"],
        "close_hash": row["close_hash"],
        "current_hash": current,
        "drift": drifted,
        "code": DRIFT if drifted else None,
    }


def drifted(conn, workspace) -> list[dict]:
    """Closed months whose totals changed after close (alerts check, WP-17)."""
    found = (drift_of(conn, workspace, r) for r in repo.list_for(conn, workspace) if r["is_closed"])
    return [d for d in found if d["drift"]]


async def drift(db, workspace, period_id) -> dict:
    def run(conn):
        row = repo.get(conn, workspace, period_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Period was not found.")
        return drift_of(conn, workspace, row)

    async with db.transaction(workspace) as session:
        return await session.run_sync(run)
