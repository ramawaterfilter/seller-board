"""Shared use-case plumbing for the costing context: revision-checked locks, audited patches
and soft deletes of revisioned rows, ownership checks, and an audited run_sync write.
Every write appends platform.audit_log in the same transaction as the change."""

from decimal import Decimal

from app.costing.repo import common
from app.errors import AppError
from app.platform.audit import append_audit
from fastapi.encoders import jsonable_encoder


def split_patch(patch: dict) -> tuple[int, dict]:
    """A PATCH body dump -> (revision, changes); 400 NO_CHANGES when nothing else is set."""
    changes = {k: v for k, v in patch.items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    return patch["revision"], changes


def decimals(data: dict, keys) -> dict:
    return {k: (Decimal(v) if k in keys and v is not None else v) for k, v in data.items()}


def check_dates(r: dict) -> None:
    if r.get("ends_on") and r["ends_on"] < r["starts_on"]:
        raise AppError(422, "VALIDATION_ERROR", "End date is before the start date.")


async def owned(session, workspace, table: str, row_id, what: str = "record") -> None:
    if row_id is None:
        return
    if not await common.exists(session, table, workspace, row_id):
        raise AppError(404, "NOT_FOUND", f"Referenced {what} was not found.")


async def locked(session, workspace, table: str, columns: str, row_id, revision) -> dict:
    row = await common.lock(session, table, columns, workspace, row_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Record was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Record changed. Refresh before trying again.")
    return dict(row)


async def patch(
    session, trace_id, workspace, actor, table, columns, row_id, changes, before, action
):
    updated = await common.update(session, table, columns, workspace, row_id, changes)
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor,
        action=action,
        trace_id=trace_id,
        entity_type=table.split(".")[1],
        entity_id=str(row_id),
        before={k: None if before[k] is None else str(before[k]) for k in changes},
        after={k: None if v is None else str(v) for k, v in changes.items()},
    )
    return updated


async def soft_delete(session, trace_id, workspace, actor, table, row_id, action) -> None:
    await common.soft_delete(session, table, workspace, row_id)
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor,
        action=action,
        trace_id=trace_id,
        entity_type=table.split(".")[1],
        entity_id=str(row_id),
    )


async def remove(db, workspace, actor, trace_id, table, columns, row_id, revision, action):
    """Revision-checked soft delete; rows are never removed."""
    async with db.transaction(workspace) as session:
        await locked(session, workspace, table, columns, row_id, revision)
        await soft_delete(session, trace_id, workspace, actor, table, row_id, action)


async def write(db, workspace, actor, trace_id, fn, action, entity_type, entity_id, after=None):
    """Run a sync use case (run_sync) and audit it in one transaction."""
    async with db.transaction(workspace) as session:
        out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action=action,
            trace_id=trace_id,
            entity_type=entity_type,
            entity_id=str(entity_id),
            after=jsonable_encoder(after) if after else None,
        )
    return out
