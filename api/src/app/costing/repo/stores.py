# ruff: noqa: E501
"""Workspace and store settings the costing context reads (ws.workspace timezone, ws.store
shipping policy; CALC-009 / CALC-082). The ws.store writes go through the workspace service."""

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
