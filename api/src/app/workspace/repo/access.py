"""Membership and demo-mode lookups behind the shared HTTP guards (app.platform.http.deps)."""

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
