"""ws.invitation rows (F-A06 / REQ-006). Tokens are stored as hashes only."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


async def list_for(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT id,email,role_name,grants,status,created_at,expires_at,accepted_at
            FROM ws.invitation WHERE workspace_id=:ws ORDER BY created_at DESC,id
        """),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, params: dict) -> None:
    """params: id, ws, email, role, grants, hash, actor, expires (IntegrityError if pending)."""
    await session.execute(
        text("""
            INSERT INTO ws.invitation(id,workspace_id,email,role_name,grants,token_hash,
                                      invited_by,expires_at)
            VALUES (:id,:ws,:email,:role,:grants,:hash,:actor,:expires)
        """).bindparams(bindparam("grants", type_=JSONB)),
        params,
    )


async def revoke(session, invitation_id, workspace) -> int:
    return (
        await session.execute(
            text("""
        UPDATE ws.invitation SET status='revoked', revision=revision+1
        WHERE id=:id AND workspace_id=:ws AND status='pending'
    """),
            {"id": invitation_id, "ws": workspace},
        )
    ).rowcount


async def unlock_by_token(session, hash) -> None:
    # Reach the row by proving possession of the token; workspace context follows.
    await session.execute(
        text("SELECT set_config('app.invitation_lookup', :hash, true)"),
        {"hash": hash},
    )


async def by_token_for_update(session, hash):
    return (
        (
            await session.execute(
                text("SELECT * FROM ws.invitation WHERE token_hash=:hash FOR UPDATE"),
                {"hash": hash},
            )
        )
        .mappings()
        .one_or_none()
    )


async def scope_to_workspace(session, workspace) -> None:
    await session.execute(
        text("SELECT set_config('app.workspace_id', :ws, true)"),
        {"ws": str(workspace)},
    )


async def mark_accepted(session, invitation_id, now, user_id) -> None:
    await session.execute(
        text("""
            UPDATE ws.invitation SET status='accepted', accepted_at=:now,
              accepted_user_id=:user, revision=revision+1 WHERE id=:id
        """),
        {"id": invitation_id, "now": now, "user": user_id},
    )
