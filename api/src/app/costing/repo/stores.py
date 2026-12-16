# ruff: noqa: E501
"""Workspace and store settings the costing context reads and writes (ws.workspace timezone,
ws.store shipping policy and refund settings; CALC-009 / CALC-082)."""

from sqlalchemy import text


async def workspace_timezone(session, workspace) -> str:
    return (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id=:ws"), {"ws": workspace}
        )
    ).scalar_one()


async def active_policies(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT id, name, shipping_policy, revision FROM ws.store
            WHERE workspace_id = :ws AND active ORDER BY name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def lock_policy(session, workspace, store_id):
    return (
        (
            await session.execute(
                text("""
            SELECT id, shipping_policy, revision FROM ws.store WHERE id = :id AND workspace_id = :ws
            FOR UPDATE"""),
                {"id": store_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def set_policy(session, workspace, store_id, policy: str):
    return (
        (
            await session.execute(
                text("""
            UPDATE ws.store
            SET shipping_policy = :policy, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING id, name, shipping_policy, revision"""),
                {"policy": policy, "id": store_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )


def set_refund_settings(conn, workspace, store_id, revision: int, settings: dict):
    return conn.execute(
        text("""UPDATE ws.store SET refund_booking = :b, refunded_cogs_policy = :p, pending_returns_unsellable = :u,
                                updated_at = now(), revision = revision + 1
                                WHERE id = :id AND workspace_id = :ws AND revision = :rev RETURNING revision"""),
        {
            "b": settings["refund_booking"],
            "p": settings["refunded_cogs_policy"],
            "u": settings["pending_returns_unsellable"],
            "id": store_id,
            "ws": workspace,
            "rev": revision,
        },
    ).scalar_one_or_none()
