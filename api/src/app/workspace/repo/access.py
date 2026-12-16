"""ws.permission_scope and ws.workspace lookups: membership, grants, demo mode, workspace labels.
Used by the shared HTTP guards (app.platform.http.deps via service/rbac.py) and /me."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def is_member(session: AsyncSession, user_id: UUID, workspace_id: UUID) -> bool:
    return (
        await session.execute(
            text("""
            SELECT EXISTS (SELECT 1 FROM ws.permission_scope
              WHERE user_id=:user AND workspace_id=:workspace
                AND (expires_at IS NULL OR expires_at>now()))
        """),
            {"user": user_id, "workspace": workspace_id},
        )
    ).scalar_one()


async def demo_mode(session: AsyncSession, workspace_id: UUID) -> bool:
    return (
        await session.execute(
            text("SELECT demo_mode FROM ws.workspace WHERE id=:id"), {"id": workspace_id}
        )
    ).scalar_one()


async def has_grant(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    function: str,
    product: str,
    market: str,
) -> bool:
    result = await session.execute(
        text("""
        SELECT EXISTS (
          SELECT 1 FROM ws.permission_scope p JOIN ws."user" u ON u.id = p.user_id
          WHERE p.user_id = :user AND p.workspace_id = :workspace AND u.status = 'active'
            AND p.function_code IN ('*', :function)
            AND p.product_scope IN ('*', :product)
            AND p.market_scope IN ('*', :market)
            AND (p.expires_at IS NULL OR p.expires_at > now())
        )
    """),
        {
            "user": user_id,
            "workspace": workspace_id,
            "function": function,
            "product": product,
            "market": market,
        },
    )
    return bool(result.scalar_one())


async def member_workspaces(session, user_id) -> list:
    return (
        (
            await session.execute(
                text("""
            SELECT DISTINCT workspace_id FROM ws.permission_scope WHERE user_id=:user
              AND (expires_at IS NULL OR expires_at>now()) ORDER BY workspace_id
        """),
                {"user": user_id},
            )
        )
        .scalars()
        .all()
    )


async def workspace_label(session, workspace_id):
    return (
        (
            await session.execute(
                text("SELECT id,name,demo_mode FROM ws.workspace WHERE id=:id"),
                {"id": workspace_id},
            )
        )
        .mappings()
        .one_or_none()
    )


async def active_grants(session, workspace, user_id):
    return (
        (
            await session.execute(
                text("""
            SELECT function_code,product_scope,market_scope FROM ws.permission_scope
            WHERE workspace_id=:workspace AND user_id=:user
              AND (expires_at IS NULL OR expires_at>now())
            ORDER BY function_code,product_scope,market_scope
        """),
                {"workspace": workspace, "user": user_id},
            )
        )
        .mappings()
        .all()
    )
