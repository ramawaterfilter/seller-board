"""Replenishment cycles per product (SCR-132, CALC-106): revisioned, soft-deleted, audited."""

from app.customers.repo import cycles as repo
from app.errors import AppError
from app.platform.audit import append_audit


def cycles(conn, workspace) -> list[dict]:
    return repo.list_cycles(conn, workspace)


async def create(db, workspace, actor, trace_id, variant_id, cycle_days: int, grace_days: int):
    async with db.transaction(workspace) as session:
        if not await repo.variant_exists(session, workspace, variant_id):
            raise AppError(404, "NOT_FOUND", "Product was not found.")
        if await repo.cycle_exists(session, workspace, variant_id):
            raise AppError(409, "CYCLE_EXISTS", "This product already has a replenishment cycle.")
        row = await repo.insert(
            session,
            {
                "ws": workspace,
                "v": variant_id,
                "cycle": cycle_days,
                "grace": grace_days,
                "user": actor,
            },
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="replenishment_cycle.created",
            trace_id=trace_id,
            entity_type="replenishment_cycle",
            entity_id=str(row["id"]),
            after={
                "variant_id": str(variant_id),
                "cycle_days": cycle_days,
                "grace_days": grace_days,
            },
        )
    return row


async def _locked(session, workspace, cycle_id, revision):
    row = await repo.lock(session, workspace, cycle_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Cycle was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Cycle changed. Refresh before trying again.")
    return row


async def update(db, workspace, actor, trace_id, cycle_id, patch: dict):
    """patch: the fields sent (exclude_unset) including the required revision."""
    changes = {k: v for k, v in patch.items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with db.transaction(workspace) as session:
        row = await _locked(session, workspace, cycle_id, patch["revision"])
        updated = await repo.update(session, workspace, cycle_id, changes)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="replenishment_cycle.updated",
            trace_id=trace_id,
            entity_type="replenishment_cycle",
            entity_id=str(cycle_id),
            before={k: row[k] for k in changes},
            after=changes,
        )
    return updated


async def delete(db, workspace, actor, trace_id, cycle_id, revision: int) -> None:
    async with db.transaction(workspace) as session:
        await _locked(session, workspace, cycle_id, revision)
        await repo.soft_delete(session, workspace, cycle_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="replenishment_cycle.deleted",
            trace_id=trace_id,
            entity_type="replenishment_cycle",
            entity_id=str(cycle_id),
        )
