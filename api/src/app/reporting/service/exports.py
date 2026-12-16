"""Report exports (WP-11 / WP-25; SCR-110). Exports are built synchronously and kept 30 days
(a worker takes over in M9). Signed links serve the latest export of an enabled schedule to
whoever holds the token until it expires; tokens are stored hashed and shown once."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

from app.errors import AppError
from app.platform.audit import append_audit
from app.reporting.repo import exports as repo
from app.reporting.service import catalogue, files

KEEP_DAYS = 30


def link_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def render(conn, workspace, user_id, code: str, f, fmt: str):
    """-> (table, content, content type, file name); 404 for an unknown report code."""
    if code not in catalogue.REPORTS:
        raise AppError(404, "NOT_FOUND", "Unknown report.")
    table = catalogue.build(conn, workspace, user_id, code, f)
    now = datetime.now(UTC)
    content, ctype, ext = files.render(table, fmt, now)
    name = f"{code}-{table.params['from']}-{table.params['to']}.{ext}"
    return table, content, ctype, name


async def store(
    session, workspace, user_id, code, params, fmt, table, content, ctype, name, schedule=None
):
    """Keep a rendered export for KEEP_DAYS; returns its id."""
    return await repo.insert(
        session,
        {
            "ws": workspace,
            "code": code,
            "params": json.dumps(params, default=str),
            "fmt": fmt,
            "schedule": schedule,
            "rows": len(table.rows),
            "name": name,
            "ctype": ctype,
            "content": content,
            "sha": hashlib.sha256(content).hexdigest(),
            "user": user_id,
            "expires": datetime.now(UTC) + timedelta(days=KEEP_DAYS),
        },
    )


async def stream(db, workspace, user_id, code, f, fmt):
    """Render without keeping a copy -> (content, content type, file name)."""
    async with db.transaction(workspace) as session:
        _, content, ctype, name = await session.run_sync(
            lambda conn: render(conn, workspace, user_id, code, f, fmt)
        )
    return content, ctype, name


async def run(db, workspace, user_id, trace_id, code, f, fmt) -> dict:
    """Build and keep an export (run history), audited."""
    async with db.transaction(workspace) as session:
        table, content, ctype, name = await session.run_sync(
            lambda conn: render(conn, workspace, user_id, code, f, fmt)
        )
        export_id = await store(
            session,
            workspace,
            user_id,
            code,
            table.params,
            fmt,
            table,
            content,
            ctype,
            name,
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="reports.exported",
            trace_id=trace_id,
            entity_type="export",
            entity_id=str(export_id),
            after={"report": code, "format": fmt, "rows": len(table.rows)},
        )
    return {
        "export_id": export_id,
        "file_name": name,
        "rows": len(table.rows),
        "format": fmt,
    }


async def history(db, workspace):
    async with db.transaction(workspace) as session:
        return await repo.list_recent(session, workspace)


async def get(db, workspace, export_id):
    async with db.transaction(workspace) as session:
        row = await repo.get(session, workspace, export_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Export was not found or has expired.")
    return row


async def shared(db, token: str, trace_id):
    """Signed private link: no session; the token is the credential (hash compared, expiry
    enforced, schedule must be enabled). Serves that schedule's latest export only."""
    async with db.sessions.begin() as session:
        sched = await repo.schedule_by_link(session, link_hash(token))
    if sched is None:
        raise AppError(404, "NOT_FOUND", "Link was not found or has expired.")
    async with db.transaction(sched["workspace_id"]) as session:
        row = await repo.latest_for_schedule(session, sched["workspace_id"], sched["id"])
        if row is None:
            raise AppError(404, "NOT_FOUND", "No export has been produced for this link yet.")
        await append_audit(
            session,
            workspace_id=sched["workspace_id"],
            actor_user_id=None,
            action="reports.link_downloaded",
            trace_id=trace_id,
            entity_type="export",
            entity_id=str(row["id"]),
        )
    return row
