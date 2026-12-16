"""The signed-in identity: /me workspaces, effective grants and logout."""

from app.platform.audit import append_audit
from app.workspace.repo import access, sessions
from app.workspace.service.session import token_hash


async def workspaces(database, user_id) -> tuple[list, list[dict]]:
    """Workspace ids the user holds an unexpired grant in, and their labels."""
    async with database.identity_transaction(user_id) as session:
        ids = await access.member_workspaces(session, user_id)
    labels = []
    for workspace_id in ids:
        async with database.transaction(workspace_id) as session:
            row = await access.workspace_label(session, workspace_id)
            if row is not None:
                labels.append(dict(row))
    return ids, labels


async def grants(database, workspace, user_id) -> list[dict]:
    async with database.transaction(workspace) as session:
        rows = await access.active_grants(session, workspace, user_id)
    return [dict(row) for row in rows]


async def logout(database, token: str, user_id, trace_id: str) -> None:
    async with database.sessions.begin() as session:
        await sessions.revoke_now(session, token_hash(token))
        await append_audit(
            session,
            workspace_id=None,
            actor_user_id=user_id,
            action="logout.success",
            trace_id=trace_id,
        )
