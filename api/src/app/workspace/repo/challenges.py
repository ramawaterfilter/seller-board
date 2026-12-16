"""ws.auth_challenge (pending MFA step) and ws.mfa_secret (enrolled TOTP) rows."""

from sqlalchemy import text


async def consume_open(session, now, user_id) -> None:
    await session.execute(
        text(
            "UPDATE ws.auth_challenge SET consumed_at=:now "
            "WHERE user_id=:user AND consumed_at IS NULL"
        ),
        {"now": now, "user": user_id},
    )


async def insert(session, *, challenge_id, user_id, method, hash, expires) -> None:
    await session.execute(
        text("""
                INSERT INTO ws.auth_challenge(id,user_id,method,code_hash,expires_at)
                VALUES (:id,:user,:method,:hash,:expires)
            """),
        {
            "id": challenge_id,
            "user": user_id,
            "method": method,
            "hash": hash,
            "expires": expires,
        },
    )


async def consume(session, challenge_id, now) -> None:
    await session.execute(
        text("UPDATE ws.auth_challenge SET consumed_at=:now WHERE id=:id"),
        {"id": challenge_id, "now": now},
    )


async def owner(session, challenge_id):
    return (
        await session.execute(
            text("SELECT user_id FROM ws.auth_challenge WHERE id=:id"), {"id": challenge_id}
        )
    ).scalar_one_or_none()


async def for_update(session, challenge_id):
    return (
        (
            await session.execute(
                text("SELECT * FROM ws.auth_challenge WHERE id=:id FOR UPDATE"),
                {"id": challenge_id},
            )
        )
        .mappings()
        .one()
    )


async def add_attempt(session, challenge_id) -> None:
    await session.execute(
        text("UPDATE ws.auth_challenge SET attempts=attempts+1 WHERE id=:id"),
        {"id": challenge_id},
    )


async def totp_secret_id(session, user_id):
    return (
        await session.execute(
            text("""
                    SELECT id FROM ws.mfa_secret WHERE user_id=:user AND method='totp'
                      AND consumed_at IS NULL
                """),
            {"user": user_id},
        )
    ).scalar_one_or_none()


async def totp_secret_for_update(session, user_id):
    return (
        (
            await session.execute(
                text("""
                    SELECT * FROM ws.mfa_secret WHERE user_id=:id AND method='totp'
                      AND consumed_at IS NULL FOR UPDATE
                """),
                {"id": user_id},
            )
        )
        .mappings()
        .one_or_none()
    )


async def set_totp_step(session, step, secret_id) -> None:
    await session.execute(
        text("UPDATE ws.mfa_secret SET last_verified_step=:step WHERE id=:id"),
        {"step": step, "id": secret_id},
    )
