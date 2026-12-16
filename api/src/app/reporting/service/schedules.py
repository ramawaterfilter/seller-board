"""Report schedules (WP-11 / WP-25; SCR-111). E-mail destinations are stored but not sent until
a sender is configured; signed-link tokens are stored hashed and shown once. Writes are
revision-checked and append platform.audit_log in the same transaction."""

import secrets
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.errors import AppError
from app.platform.audit import append_audit
from app.reporting.repo import schedules as repo
from app.reporting.service import catalogue, exports

LINK_DAYS = 30


def next_run(after: datetime, frequency: str, hour: int, tz: str) -> datetime:
    """Next run strictly after `after`, at `hour` local time: daily, Monday weekly, or the
    first of the month."""
    local = after.astimezone(ZoneInfo(tz))
    candidate = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    while True:
        if candidate > local and (
            frequency == "daily"
            or (frequency == "weekly" and candidate.weekday() == 0)
            or (frequency == "monthly" and candidate.day == 1)
        ):
            return candidate.astimezone(UTC)
        candidate = (candidate + timedelta(days=1)).replace(hour=hour)


async def list_schedules(db, workspace):
    async with db.transaction(workspace) as session:
        return await repo.list_active(session, workspace)


async def create(db, workspace, user_id, trace_id, body) -> tuple:
    """body: ScheduleBody -> (row, token or None)."""
    if body.report_code not in catalogue.REPORTS:
        raise AppError(400, "VALIDATION_ERROR", "Unknown report.")
    if body.destination == "email" and not body.destination_ref:
        raise AppError(400, "VALIDATION_ERROR", "Give the e-mail address for this schedule.")
    token = secrets.token_urlsafe(32) if body.destination == "signed_link" else None
    async with db.transaction(workspace) as session:
        tz = await repo.workspace_timezone(session, workspace)
        row = await repo.insert(
            session,
            {
                "ws": workspace,
                "name": body.name,
                "code": body.report_code,
                "params": body.params.model_dump_json(by_alias=True),
                "freq": body.frequency,
                "hour": body.hour,
                "tz": tz,
                "fmt": body.format,
                "dest": body.destination,
                "ref": body.destination_ref,
                "hash": exports.link_hash(token) if token else None,
                "expires": datetime.now(UTC) + timedelta(days=LINK_DAYS) if token else None,
                "next": next_run(datetime.now(UTC), body.frequency, body.hour, tz),
                "user": user_id,
            },
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="reports.schedule_created",
            trace_id=trace_id,
            entity_type="report_schedule",
            entity_id=str(row["id"]),
            after={"report": body.report_code, "destination": body.destination},
        )
    return row, token


async def _lock_schedule(session, workspace, schedule_id, revision):
    row = await repo.lock(session, workspace, schedule_id)
    if row is None or row["deleted_at"] is not None:
        raise AppError(404, "NOT_FOUND", "Schedule was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Schedule changed. Refresh before trying again.")
    return row


async def update(db, workspace, user_id, trace_id, schedule_id, patch: dict):
    """patch: SchedulePatch dump (exclude_unset) including revision."""
    changes = {k: v for k, v in patch.items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with db.transaction(workspace) as session:
        row = await _lock_schedule(session, workspace, schedule_id, patch["revision"])
        merged = {**row, **changes}
        changes["next_run_at"] = next_run(
            datetime.now(UTC), merged["frequency"], merged["hour"], row["timezone"]
        )
        out = await repo.update(session, workspace, schedule_id, changes)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="reports.schedule_updated",
            trace_id=trace_id,
            entity_type="report_schedule",
            entity_id=str(schedule_id),
            after={k: str(v) for k, v in changes.items()},
        )
    return out


async def delete(db, workspace, user_id, trace_id, schedule_id, revision: int) -> None:
    async with db.transaction(workspace) as session:
        await _lock_schedule(session, workspace, schedule_id, revision)
        await repo.soft_delete(session, workspace, schedule_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="reports.schedule_deleted",
            trace_id=trace_id,
            entity_type="report_schedule",
            entity_id=str(schedule_id),
        )


async def renew_link(db, workspace, user_id, trace_id, schedule_id, revision: int) -> tuple:
    """A new token replaces the old one (the old link stops working at once) -> (row, token)."""
    token = secrets.token_urlsafe(32)
    async with db.transaction(workspace) as session:
        row = await _lock_schedule(session, workspace, schedule_id, revision)
        if row["destination"] != "signed_link":
            raise AppError(400, "VALIDATION_ERROR", "This schedule does not deliver by link.")
        out = await repo.set_link(
            session,
            workspace,
            schedule_id,
            exports.link_hash(token),
            datetime.now(UTC) + timedelta(days=LINK_DAYS),
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="reports.link_renewed",
            trace_id=trace_id,
            entity_type="report_schedule",
            entity_id=str(schedule_id),
        )
    return out, token


async def run_due(db, workspace, user_id, trace_id, filters_of) -> list[dict]:
    """Run every enabled schedule whose time has come (the worker does this from M9).
    filters_of: stored params (JSON) -> Filters."""
    now = datetime.now(UTC)
    ran = []
    async with db.transaction(workspace) as session:
        due = await repo.lock_due(session, workspace, now)
        for s in due:
            f = filters_of(s["params"])
            table, content, ctype, name = await session.run_sync(
                lambda conn, s=s, f=f: exports.render(
                    conn, workspace, user_id, s["report_code"], f, s["format"]
                )
            )
            await exports.store(
                session,
                workspace,
                user_id,
                s["report_code"],
                table.params,
                s["format"],
                table,
                content,
                ctype,
                name,
                s["id"],
            )
            await repo.mark_run(
                session,
                workspace,
                s["id"],
                now,
                next_run(now, s["frequency"], s["hour"], s["timezone"]),
            )
            ran.append(
                {
                    "schedule": s["name"],
                    "rows": len(table.rows),
                    "delivered": s["destination"] == "signed_link",
                }
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="reports.schedules_run",
            trace_id=trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after={"ran": len(ran)},
        )
    return ran
