"""ws."user" rows: sign-in lookups, lockout counters, password hashes, status."""

from sqlalchemy import text


async def by_email_for_update(session, email):
    result = await session.execute(
        text('SELECT * FROM ws."user" WHERE email=:email FOR UPDATE'), {"email": email}
    )
    return result.mappings().one_or_none()


async def by_id_for_update(session, user_id):
    return (
        (
            await session.execute(
                text('SELECT * FROM ws."user" WHERE id=:id FOR UPDATE'), {"id": user_id}
            )
        )
        .mappings()
        .one()
    )


async def record_failure(session, user_id, until) -> None:
    await session.execute(
        text("""
            UPDATE ws."user" SET failed_attempts=failed_attempts+1,
              locked_until=CASE WHEN failed_attempts+1>=5 THEN :until ELSE locked_until END
            WHERE id=:id
        """),
        {"id": user_id, "until": until},
    )


async def clear_lock(session, user_id) -> None:
    await session.execute(
        text('UPDATE ws."user" SET failed_attempts=0, locked_until=NULL WHERE id=:id'),
        {"id": user_id},
    )


async def set_password_hash(session, user_id, hashed) -> None:
    await session.execute(
        text('UPDATE ws."user" SET password_hash=:hash WHERE id=:id'),
        {"hash": hashed, "id": user_id},
    )


async def status(session, user_id):
    return (
        await session.execute(text('SELECT status FROM ws."user" WHERE id=:id'), {"id": user_id})
    ).scalar_one_or_none()


async def set_status(session, user_id, status) -> int:
    return (
        await session.execute(
            text('UPDATE ws."user" SET status=:status,revision=revision+1 WHERE id=:id'),
            {"status": status, "id": user_id},
        )
    ).rowcount


async def credential_by_email(session, email):
    return (
        (
            await session.execute(
                text('SELECT id,password_hash,status FROM ws."user" WHERE email=:email'),
                {"email": email},
            )
        )
        .mappings()
        .one_or_none()
    )


async def insert_active(session, *, user_id, email, name, hashed) -> None:
    await session.execute(
        text("""
                INSERT INTO ws."user"(id,email,display_name,password_hash,status)
                VALUES (:id,:email,:name,:hash,'active')
            """),
        {"id": user_id, "email": email, "name": name, "hash": hashed},
    )


async def activate(session, *, user_id, name, hashed) -> None:
    # Never overwrite an existing credential; only activate and fill a blank password.
    await session.execute(
        text("""
                UPDATE ws."user" SET status='active', display_name=:name,
                  password_hash=COALESCE(password_hash,:hash), failed_attempts=0, locked_until=NULL
                WHERE id=:id
            """),
        {"id": user_id, "name": name, "hash": hashed},
    )


async def directory(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT DISTINCT u.id,u.email,u.display_name,u.status,u.mfa_email_enabled
            FROM ws."user" u JOIN ws.permission_scope p ON p.user_id=u.id
            WHERE p.workspace_id=:ws
            ORDER BY u.display_name,u.id
        """),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def member_by_email(session, email, workspace):
    return (
        await session.execute(
            text("""
        SELECT 1 FROM ws."user" u JOIN ws.permission_scope p ON p.user_id=u.id
        WHERE lower(u.email::text)=lower(:email) AND p.workspace_id=:ws
    """),
            {"email": email, "ws": workspace},
        )
    ).scalar_one_or_none()
