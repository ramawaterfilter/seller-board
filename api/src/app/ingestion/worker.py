"""WP-12 Shopify sync worker (REQ-123, CON-05): runs queued ing.sync_job rows outside the API
process and queues scheduled syncs. Postgres is the queue (jobs mirrored in Postgres, ADR-001);
the cross-workspace reads go through the SECURITY DEFINER functions of migration 0024, every
other statement runs as app_rw under RLS in the job's workspace.

A scheduled sync runs with the permissions of the person who last asked for a sync on that
connector (params.requested_by); a connector nobody has synced manually is never scheduled.

Run from the repository root:  uv run python scripts/run_sync_worker.py [--once]
(or from api/src:  uv run python -m app.ingestion.worker [--once]).
"""

import argparse
import asyncio
import logging
import signal
import time
from uuid import UUID, uuid4

from app.ingestion.service import shopify
from app.platform.audit import append_audit
from app.platform.database import Database
from app.settings import Settings, get_settings
from sqlalchemy import text

log = logging.getLogger("rci.sync_worker")
SCHEDULE_EVERY_SECONDS = 300  # how often due connectors are looked up (the interval is a setting)


async def _call(database: Database, sql: str, params: dict | None = None) -> list:
    """A queue function call; no workspace is set (the definer function spans workspaces)."""
    async with database.sessions.begin() as session:
        return list((await session.execute(text(sql), params or {})).mappings().all())


def stale_seconds(settings: Settings) -> int:
    # Same deadline the API uses before a manual retry: the sync timeout plus 5 minutes' slack.
    return max(900, settings.sync_timeout_seconds + 300)


async def schedule(database: Database, settings: Settings) -> int:
    due = await _call(
        database,
        "SELECT * FROM ing.due_sync_connectors(make_interval(mins => :m))",
        {"m": settings.sync_interval_minutes},
    )
    queued = 0
    for row in due:
        job_id, trace = uuid4(), uuid4().hex
        async with database.transaction(row["workspace_id"]) as session:
            # A manual sync queued meanwhile wins (ux_shopify_sync_active); skip quietly.
            inserted = (
                await session.execute(
                    text("""INSERT INTO ing.sync_job(id,workspace_id,connector_id,job_type,
                      trace_id,params) VALUES (:id,:ws,:c,'shopify.scheduled',:trace,
                      jsonb_build_object('requested_by',CAST(:u AS text),'trigger','schedule'))
                      ON CONFLICT DO NOTHING RETURNING id"""),
                    {
                        "id": job_id,
                        "ws": row["workspace_id"],
                        "c": row["connector_id"],
                        "trace": trace,
                        "u": str(row["requested_by"]),
                    },
                )
            ).scalar_one_or_none()
            if inserted is None:
                continue
            await append_audit(
                session,
                workspace_id=row["workspace_id"],
                actor_user_id=None,
                action="shopify.sync_scheduled",
                trace_id=trace,
                entity_type="connector",
                entity_id=str(row["connector_id"]),
                after={"job_id": str(job_id), "requested_by": str(row["requested_by"])},
            )
        queued += 1
        log.info(
            "sync job=%s connector=%s state=queued trigger=schedule", job_id, row["connector_id"]
        )
    return queued


async def run_job(database: Database, settings: Settings, job) -> None:
    ws, job_id = job["workspace_id"], job["id"]
    try:
        user = UUID((job["params"] or {}).get("requested_by"))
    except (TypeError, ValueError):
        user = None
    if user is None:
        async with database.transaction(ws) as session:
            await session.execute(
                text("""UPDATE ing.sync_job SET state='failed',error_code='SYNC_NO_REQUESTER',
                  finished_at=now() WHERE id=:id AND workspace_id=:ws"""),
                {"id": job_id, "ws": ws},
            )
            await append_audit(
                session,
                workspace_id=ws,
                actor_user_id=None,
                action="shopify.sync_failed",
                trace_id=job["trace_id"],
                entity_type="connector",
                entity_id=str(job["connector_id"]),
                after={"job_id": str(job_id), "error_code": "SYNC_NO_REQUESTER"},
            )
    else:
        await shopify.run_sync(
            database, settings, ws, user, job["connector_id"], job_id, job["trace_id"]
        )
    async with database.transaction(ws) as session:
        state, error = (
            await session.execute(
                text("SELECT state, error_code FROM ing.sync_job WHERE id=:id"), {"id": job_id}
            )
        ).one()
    log.info(
        "sync job=%s connector=%s state=%s error=%s", job_id, job["connector_id"], state, error
    )


async def run(settings: Settings, *, once: bool = False, poll_seconds: float = 5.0) -> None:
    # ponytail: one process, jobs one at a time; more worker processes are safe (SKIP LOCKED
    # claim, one active job per connector) when throughput needs it.
    database = Database(settings.database_url.get_secret_value())
    task = asyncio.current_task()
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    except (NotImplementedError, RuntimeError):
        pass  # Windows: Ctrl+C (KeyboardInterrupt) cancels the task via asyncio.run
    next_schedule = 0.0
    try:
        while True:
            job = None
            try:
                swept = (
                    await _call(
                        database,
                        "SELECT ing.fail_stale_sync_jobs(make_interval(secs => :s)) AS n",
                        {"s": stale_seconds(settings)},
                    )
                )[0]["n"]
                if swept:
                    log.warning("sync stale jobs failed=%s error=SYNC_INTERRUPTED", swept)
                if once or time.monotonic() >= next_schedule:
                    await schedule(database, settings)
                    next_schedule = time.monotonic() + SCHEDULE_EVERY_SECONDS
                claimed = await _call(database, "SELECT * FROM ing.claim_sync_job()")
                job = claimed[0] if claimed else None
                if job:
                    # A cancel inside run_sync marks the job SYNC_INTERRUPTED and returns.
                    await run_job(database, settings, job)
            except Exception as exc:  # keep polling; log the class only, never provider bodies
                log.error("sync worker tick failed error=%s", type(exc).__name__)
            if once or task.cancelling():
                return
            if job is None:
                await asyncio.sleep(poll_seconds)
    finally:
        await database.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run queued and scheduled Shopify syncs.")
    parser.add_argument("--once", action="store_true", help="one schedule tick + one job")
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if settings.database_url is None:
        raise SystemExit("RCI_DATABASE_URL is not configured.")
    try:
        asyncio.run(run(settings, once=args.once, poll_seconds=args.poll_seconds))
    except (KeyboardInterrupt, asyncio.CancelledError):
        log.info("sync worker stopped")


if __name__ == "__main__":
    main()
