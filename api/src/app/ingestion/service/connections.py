"""Shopify connection use cases behind `api/shopify.py` (CON-05, WP-12): add, verify, sync,
state, store link, normalise, reconciliation and GDPR requests. Every change is audited in the
same transaction. `probe` and `run_sync` are bound at import (as the router bound them before
the split), so tests that patch `service.shopify.probe` keep their old reach."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

from app.errors import AppError
from app.ingestion.connectors.shopify.client import API_VERSION
from app.ingestion.repo import connectors, sync_jobs, webhooks
from app.ingestion.service.credentials import remove_credentials
from app.ingestion.service.shopify import (
    authorize,
    connection,
    probe,
    public_connection,
    run_sync,
    update_config,
)
from app.platform.audit import append_audit
from sqlalchemy.exc import IntegrityError


async def _audit(session, workspace, actor, trace_id, action, connector_id, **extra) -> None:
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor,
        action=action,
        trace_id=trace_id,
        entity_type="connector",
        entity_id=str(connector_id),
        **extra,
    )


async def list_all(db, settings, workspace, actor) -> dict:
    async with db.transaction(workspace) as session:
        rows = await connectors.list_permitted(session, workspace, actor)
        demo = await connectors.demo_mode(session, workspace)
    return {"connections": [public_connection(r, settings) for r in rows], "demo_mode": demo}


async def create(db, settings, workspace, actor, trace_id, config: dict) -> dict:
    connector_id = uuid4()
    try:
        async with db.transaction(workspace) as session:
            await authorize(session, workspace, actor, config["country"], write=True)
            await connectors.insert(
                session,
                connector_id,
                workspace,
                API_VERSION,
                config,
                f"devfile:shopify/{connector_id}",
            )
            await _audit(
                session,
                workspace,
                actor,
                trace_id,
                "shopify.connection_created",
                connector_id,
                after={"mode": "read"},
            )
            row = await connection(session, workspace, actor, connector_id)
    except IntegrityError:
        raise AppError(
            409, "SHOPIFY_ALREADY_ADDED", "This store is already added to the workspace."
        ) from None
    return public_connection(row, settings)


async def check(db, settings, workspace, actor, trace_id, connector_id) -> dict:
    async with db.transaction(workspace) as session:
        row = await connection(session, workspace, actor, connector_id, write=True)
    try:
        _, metadata = await probe(settings, row)
    except AppError as exc:
        async with db.transaction(workspace) as session:
            await connection(session, workspace, actor, connector_id, write=True)
            await connectors.record_check_error(session, connector_id, exc.code)
            await _audit(
                session,
                workspace,
                actor,
                trace_id,
                "shopify.check_failed",
                connector_id,
                after={"error_code": exc.code},
            )
        raise
    async with db.transaction(workspace) as session:
        current = await connection(session, workspace, actor, connector_id, write=True, lock=True)
        if current["revision"] != row["revision"]:
            raise AppError(
                409, "REVISION_CONFLICT", "Connection changed during verification. Try again."
            )
        await update_config(session, workspace, connector_id, {**current["config"], **metadata})
        await _audit(
            session, workspace, actor, trace_id, "shopify.connection_verified", connector_id
        )
        return public_connection(
            await connection(session, workspace, actor, connector_id), settings
        )


async def start_sync(
    db, settings, workspace, actor, trace_id, connector_id, run_later, full=False
) -> dict:
    """Queue one manual sync. `run_later(fn, *args)` runs it in-process after the response
    (inline runner, the local default); the worker runner leaves it to the sync worker.
    `full`: the run also re-reads the 60-day window (e.g. after the order query gained fields),
    besides the changes since the cursor; audited with the queue event."""
    job_id = uuid4()
    async with db.transaction(workspace) as session:
        row = await connection(session, workspace, actor, connector_id, write=True, lock=True)
        if row["status"] != "connected" or row["kill_switch"]:
            raise AppError(
                409, "SHOPIFY_NOT_CONNECTED", "Verify an active connection before syncing."
            )
        # Interrupted jobs can be retried manually after their execution deadline (15 minutes,
        # or the sync timeout plus 5 minutes of queue slack when that is longer).
        await sync_jobs.fail_interrupted(
            session, connector_id, timedelta(seconds=max(900, settings.sync_timeout_seconds + 300))
        )
        await sync_jobs.cancel_pending_retry(session, connector_id)
        # The scheduler can queue between the check and the insert; the unique active-job index
        # then skips the insert and the answer is the same 409.
        if await sync_jobs.has_active(session, connector_id) or not await sync_jobs.insert_manual(
            session, job_id, workspace, connector_id, trace_id, str(actor)
        ):
            raise AppError(409, "SHOPIFY_SYNC_ACTIVE", "This store already has a sync in progress.")
        if full:
            await connectors.request_full_window(session, workspace, connector_id)
        await _audit(
            session,
            workspace,
            actor,
            trace_id,
            "shopify.sync_queued",
            connector_id,
            after={"job_id": str(job_id), "full": full},
        )
    if settings.sync_runner == "worker":
        return {
            "job_id": job_id,
            "state": "queued",
            "runner": "worker",
        }  # the sync worker claims it
    # Inline (local default): the job runs in-process after the response.
    run_later(run_sync, db, settings, workspace, actor, connector_id, job_id, trace_id)
    return {"job_id": job_id, "state": "queued", "runner": "inline"}


async def jobs(db, workspace, actor, connector_id) -> dict:
    async with db.transaction(workspace) as session:
        await connection(session, workspace, actor, connector_id)
        rows = await sync_jobs.recent(session, connector_id)
    return {"jobs": [dict(r) | {"trigger": r["params"].get("trigger")} for r in rows]}


async def change_state(
    db, settings, workspace, actor, trace_id, connector_id, status: str, revision: int
) -> dict:
    async with db.transaction(workspace) as session:
        row = await connection(session, workspace, actor, connector_id, write=True, lock=True)
        if row["revision"] != revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Connection changed. Refresh before trying again."
            )
        if status == "disconnected":
            remove_credentials(settings, connector_id)
        await connectors.set_status(session, connector_id, status)
        await _audit(
            session,
            workspace,
            actor,
            trace_id,
            "shopify.state_changed",
            connector_id,
            after={"status": status},
        )
        return public_connection(
            await connection(session, workspace, actor, connector_id), settings
        )


async def link_store(
    db, settings, workspace, actor, trace_id, connector_id, store_id, revision: int
) -> dict:
    async with db.transaction(workspace) as session:
        row = await connection(session, workspace, actor, connector_id, write=True, lock=True)
        if row["revision"] != revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Connection changed. Refresh before trying again."
            )
        store = await connectors.store_for_link(session, workspace, store_id, connector_id)
        if store is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        if store["channel"] != "shopify":
            raise AppError(422, "STORE_CHANNEL_MISMATCH", "Choose a Shopify store.")
        if store["legal_entity_id"] is None:
            raise AppError(422, "STORE_ENTITY_MISSING", "Give the store a legal entity first.")
        if store["taken"]:
            raise AppError(409, "STORE_ALREADY_LINKED", "That store already has a connection.")
        if store["market"] != row["config"]["country"]:
            raise AppError(
                422, "STORE_MARKET_MISMATCH", "The store's market differs from the shop's country."
            )
        await connectors.link_store(session, workspace, connector_id, store_id)
        await _audit(
            session,
            workspace,
            actor,
            trace_id,
            "shopify.store_linked",
            connector_id,
            after={"store_id": str(store_id)},
        )
        return public_connection(
            await connection(session, workspace, actor, connector_id), settings
        )


async def normalize_now(db, workspace, actor, trace_id, connector_id) -> dict:
    from app.ingestion.service.shopify_normalize import normalize

    async with db.transaction(workspace) as session:
        await connection(session, workspace, actor, connector_id, write=True)
        summary = await session.run_sync(lambda conn: normalize(conn, workspace, connector_id))
        await _audit(
            session,
            workspace,
            actor,
            trace_id,
            "shopify.normalized",
            connector_id,
            after={"orders_written": summary["orders"]["orders_written"]},
        )
    return summary


async def reconciliation(db, workspace, actor, connector_id) -> dict:
    from app.ingestion.service.shopify_normalize import reconciliation as recon

    async with db.transaction(workspace) as session:
        row = await connection(session, workspace, actor, connector_id)
        days = await session.run_sync(lambda conn: recon(conn, workspace, connector_id))
    currency = row["config"].get("currency")

    def amount(value):
        return (
            None
            if value is None
            else {
                "amount": format(Decimal(value).quantize(Decimal("0.0001")), "f"),
                "currency": currency,
            }
        )

    return {
        "days": [
            d | {"raw_total": amount(d["raw_total"]), "ledger_total": amount(d["ledger_total"])}
            for d in days
        ],
        "summary": row.get("normalize_summary") or {},
        "normalized_at": row.get("normalized_at"),
        "sync_due": row.get("sync_due"),
    }


async def gdpr_requests(db, workspace, actor, connector_id) -> dict:
    async with db.transaction(workspace) as session:
        await connection(session, workspace, actor, connector_id)
        rows = await webhooks.gdpr_requests(session, workspace, connector_id)
    return {"items": [dict(r) for r in rows]}


async def gdpr_handled(db, workspace, actor, trace_id, connector_id, request_id, notes) -> dict:
    async with db.transaction(workspace) as session:
        await connection(session, workspace, actor, connector_id, write=True)
        done = await webhooks.mark_gdpr_handled(
            session, workspace, connector_id, request_id, actor, notes
        )
        if done is None:
            raise AppError(404, "NOT_FOUND", "Open request was not found.")
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="shopify.gdpr_handled",
            trace_id=trace_id,
            entity_type="gdpr_request",
            entity_id=str(request_id),
        )
    return {"id": request_id, "handled": True}


MANUAL_ADS_NS = UUID("7d0c3f6a-2b8e-4f1d-9a5c-6e4b3a2f1d0e")


def manual_ads_connector(conn, workspace) -> UUID:
    """The one ing.connector row per workspace behind manual ad accounts (WP-37; raw-first
    ledger writes need a connector). Hidden from the connections list; sync (run_sync) only."""
    connector = uuid5(MANUAL_ADS_NS, str(workspace))
    connectors.insert_manual_ads(
        conn, {"id": connector, "ws": workspace, "ref": f"manual:ads/{connector}"}
    )
    return connector
