"""Store-level costing settings: shipping policy (WP-13 / WP-35) and refund settings
(CALC-082 booking period, CALC-009 COGS restoration), plus the workspace's today."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.costing.repo import stores
from app.costing.service import records
from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.service import settings as workspace_settings

SHIPPING_POLICIES = ("sum", "highest")


async def workspace_today(session, workspace) -> date:
    tz = await stores.workspace_timezone(session, workspace)
    return datetime.now(ZoneInfo(tz)).date()


async def set_shipping_policy(db, workspace, actor, trace_id, store_id, revision, policy) -> dict:
    if policy not in SHIPPING_POLICIES:
        raise AppError(400, "VALIDATION_ERROR", "Shipping policy must be sum or highest.")
    async with db.transaction(workspace) as session:
        row = await stores.lock_policy(session, workspace, store_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        if row["revision"] != revision:
            raise AppError(409, "REVISION_CONFLICT", "Store changed. Refresh before trying again.")
        updated = await workspace_settings.set_store_shipping_policy(
            session, workspace, store_id, policy
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="store.shipping_policy_updated",
            trace_id=trace_id,
            entity_type="store",
            entity_id=str(store_id),
            before={"shipping_policy": row["shipping_policy"]},
            after={"shipping_policy": policy},
        )
    return dict(updated)


async def set_refund_settings(db, workspace, actor, trace_id, store_id, revision, settings):
    """CALC-082 booking period and CALC-009 COGS restoration for one store."""

    def put(c):
        row = workspace_settings.set_store_refund_settings(
            c, workspace, store_id, revision, settings
        )
        if row is None:
            raise AppError(
                409,
                "REVISION_CONFLICT",
                "The store changed or was not found; reload and try again.",
            )
        return {"id": store_id, "revision": row}

    return await records.write(
        db,
        workspace,
        actor,
        trace_id,
        put,
        "store.refund_settings_updated",
        "store",
        store_id,
        after=settings,
    )
