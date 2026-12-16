"""ws.permission_scope grants and ws.role rows for user and invitation management (F-A06)."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def admin_count(session: AsyncSession, workspace: UUID, exclude: UUID | None) -> int:
    row = await session.execute(
        text("""
        SELECT count(DISTINCT p.user_id) FROM ws.permission_scope p
        JOIN ws."user" u ON u.id = p.user_id
        WHERE p.workspace_id = :ws AND u.status = 'active'
          AND p.function_code IN ('*','users.manage')
          AND p.user_id <> COALESCE(CAST(:exclude AS uuid),
                '00000000-0000-0000-0000-000000000000'::uuid)
    """),
        {"ws": workspace, "exclude": str(exclude) if exclude else None},
    )
    return int(row.scalar_one())


async def role_id(session: AsyncSession, workspace: UUID, name: str):
    return (
        await session.execute(
            text("SELECT id FROM ws.role WHERE workspace_id=:ws AND name=:name"),
            {"ws": workspace, "name": name},
        )
    ).scalar_one_or_none()


async def insert_role(session: AsyncSession, created: UUID, workspace: UUID, name: str) -> None:
    await session.execute(
        text(
            "INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,:name) "
            "ON CONFLICT DO NOTHING"
        ),
        {"id": created, "ws": workspace, "name": name},
    )


async def existing_role_id(session: AsyncSession, workspace: UUID, name: str):
    return (
        await session.execute(
            text("SELECT id FROM ws.role WHERE workspace_id=:ws AND name=:name"),
            {"ws": workspace, "name": name},
        )
    ).scalar_one()


async def workspace_grants(session: AsyncSession, workspace: UUID):
    return (
        (
            await session.execute(
                text("""
            SELECT p.user_id,p.function_code,p.product_scope,p.market_scope,r.name AS role_name
            FROM ws.permission_scope p
            JOIN ws.role r ON r.id=p.role_id AND r.workspace_id=p.workspace_id
            WHERE p.workspace_id=:ws
            ORDER BY p.user_id,p.function_code,p.product_scope,p.market_scope
        """),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def user_grants(session: AsyncSession, workspace: UUID, user_id: UUID):
    return (
        (
            await session.execute(
                text("""
            SELECT function_code,product_scope,market_scope FROM ws.permission_scope
            WHERE workspace_id=:ws AND user_id=:user
            ORDER BY function_code,product_scope,market_scope
        """),
                {"ws": workspace, "user": user_id},
            )
        )
        .mappings()
        .all()
    )


async def is_member(session: AsyncSession, workspace: UUID, user_id: UUID):
    return (
        await session.execute(
            text("SELECT 1 FROM ws.permission_scope WHERE workspace_id=:ws AND user_id=:user"),
            {"ws": workspace, "user": user_id},
        )
    ).scalar_one_or_none()


async def delete_user_grants(session: AsyncSession, workspace: UUID, user_id: UUID) -> None:
    await session.execute(
        text("DELETE FROM ws.permission_scope WHERE workspace_id=:ws AND user_id=:user"),
        {"ws": workspace, "user": user_id},
    )


async def insert_grant(session: AsyncSession, params: dict) -> None:
    """params: ws, user, role, code, product, market, actor."""
    await session.execute(
        text("""
            INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                            product_scope,market_scope,granted_by)
            VALUES (:ws,:user,:role,:code,:product,:market,:actor)
        """),
        params,
    )


async def insert_grant_if_absent(session: AsyncSession, params: dict) -> None:
    """params: ws, user, role, code, product, market, actor."""
    await session.execute(
        text("""
                INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                                product_scope,market_scope,granted_by)
                VALUES (:ws,:user,:role,:code,:product,:market,:actor)
                ON CONFLICT DO NOTHING
            """),
        params,
    )
