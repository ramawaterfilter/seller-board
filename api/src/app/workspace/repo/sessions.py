"""ws.session rows. Only token hashes are stored or queried, never tokens."""

from sqlalchemy import text


async def insert(session, *, user_id, hash, now, expires, mfa_verified_at) -> None:
    await session.execute(
        text("""
        INSERT INTO ws.session
          (user_id,token_hash,created_at,last_seen_at,expires_at,mfa_verified_at)
        VALUES (:user,:hash,:now,:now,:expires,:mfa_verified_at)
    """),
        {
            "user": user_id,
            "hash": hash,
            "now": now,
            "expires": expires,
            "mfa_verified_at": mfa_verified_at,
        },
    )


async def active_user_for_update(session, *, hash, now, idle_limit, allow_password):
    result = await session.execute(
        text("""
            SELECT u.id,u.email,u.display_name,
              CASE WHEN s.mfa_verified_at IS NULL THEN 'password' ELSE 'mfa' END
                AS authentication_method FROM ws.session s
            JOIN ws."user" u ON u.id=s.user_id
            WHERE s.token_hash=:hash AND s.revoked_at IS NULL AND u.status='active'
              AND (s.mfa_verified_at IS NOT NULL OR :allow_password) AND s.expires_at>:now
              AND s.last_seen_at>:idle_limit
            FOR UPDATE OF s
        """),
        {
            "hash": hash,
            "now": now,
            "idle_limit": idle_limit,
            "allow_password": allow_password,
        },
    )
    return result.mappings().one_or_none()


async def touch(session, now, hash) -> None:
    await session.execute(
        text("UPDATE ws.session SET last_seen_at=:now WHERE token_hash=:h"),
        {"now": now, "h": hash},
    )


async def revoke_at(session, now, hash) -> None:
    await session.execute(
        text("UPDATE ws.session SET revoked_at=:now WHERE token_hash=:h"),
        {"now": now, "h": hash},
    )


async def revoke_now(session, hash) -> None:
    await session.execute(
        text("UPDATE ws.session SET revoked_at=now() WHERE token_hash=:hash"),
        {"hash": hash},
    )


async def last_logins(session, workspace) -> dict:
    return dict(
        (
            await session.execute(
                text("""
            SELECT user_id,max(created_at) FROM ws.session
            WHERE user_id IN (SELECT user_id FROM ws.permission_scope WHERE workspace_id=:ws)
            GROUP BY user_id
        """),
                {"ws": workspace},
            )
        ).all()
    )
