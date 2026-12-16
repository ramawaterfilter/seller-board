import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app.errors import AppError
from app.workspace.repo import sessions


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return hashlib.sha256(f"csrf:{token}".encode()).hexdigest()


async def issue_session(session, user_id, now: datetime, *, mfa_verified: bool = True) -> str:
    token = secrets.token_urlsafe(32)
    await sessions.insert(
        session,
        user_id=user_id,
        hash=token_hash(token),
        now=now,
        expires=now + timedelta(days=7),
        mfa_verified_at=now if mfa_verified else None,
    )
    return token


async def authenticated_user(database, token: str | None, *, allow_password_login: bool = False):
    if not token or len(token) > 256:
        raise AppError(401, "AUTH_REQUIRED", "Sign in to continue.")
    now = datetime.now(UTC)
    async with database.sessions.begin() as session:
        user = await sessions.active_user_for_update(
            session,
            hash=token_hash(token),
            now=now,
            idle_limit=now - timedelta(hours=12),
            allow_password=allow_password_login,
        )
        if user is not None:
            await sessions.touch(session, now, token_hash(token))
    if user is None:
        raise AppError(401, "AUTH_REQUIRED", "Sign in to continue.")
    return dict(user)
