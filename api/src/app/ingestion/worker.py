"""WP-12 Shopify sync worker (REQ-123, CON-05): runs queued ing.sync_job rows outside the API
process and queues scheduled syncs. Postgres is the queue (jobs mirrored in Postgres, ADR-001);
the cross-workspace reads go through the SECURITY DEFINER functions of migration 0024, every
other statement runs as app_rw under RLS in the job's workspace. Due stock feeds (WP-15,
inv.claim_due_stock_feed) run on the same schedule tick.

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

from app.ingestion.repo import sync_jobs
from app.ingestion.repo.sync_jobs import queue_call as _call  # noqa: F401  (tests call it)
from app.ingestion.service import shopify
from app.inventory.service import stock_feeds
from app.platform.audit import append_audit
from app.platform.database import Database
from app.settings import Settings, get_settings

log = logging.getLogger("rci.sync_worker")
SCHEDULE_EVERY_SECONDS = 300  # how often due connectors are looked up (the interval is a setting)


def stale_seconds(settings: Settings) -> int:
    # Same deadline the API uses before a manual retry: the sync timeout plus 5 minutes' slack.
    return max(900, settings.sync_timeout_seconds + 300)


async def schedule(database: Database, settings: Settings) -> int:
    due = await sync_jobs.due_connectors(database, settings.sync_interval_minutes)
    queued = 0
    for row in due:
        job_id, trace = uuid4(), uuid4().hex
        async with database.transaction(row["workspace_id"]) as session:
            # A manual sync queued meanwhile wins (ux_shopify_sync_active); skip quietly.
            inserted = await sync_jobs.insert_scheduled(
                session,
                job_id,
                row["workspace_id"],
                row["connector_id"],
                trace,
                str(row["requested_by"]),
            )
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
            await sync_jobs.fail_no_requester(session, ws, job_id)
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
        state, error = await sync_jobs.outcome(session, job_id)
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
                swept = await sync_jobs.fail_stale(database, stale_seconds(settings))
                if swept:
                    log.warning("sync stale jobs failed=%s error=SYNC_INTERRUPTED", swept)
                if once or time.monotonic() >= next_schedule:
                    await schedule(database, settings)
                    await stock_feeds.run_due(database)  # WP-15 stock feeds, interval per feed
                    next_schedule = time.monotonic() + SCHEDULE_EVERY_SECONDS
                claimed = await sync_jobs.claim(database)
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
