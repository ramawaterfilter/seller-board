"""Suppliers (SCR-062): revisioned, audited. Nothing is sent to a supplier."""

from app.errors import AppError
from app.inventory.repo import suppliers as repo
from app.platform.audit import append_audit


async def list_suppliers(db, workspace):
    async with db.transaction(workspace) as session:
        return await repo.list_suppliers(session, workspace)


async def create(db, workspace, actor, trace_id, data: dict):
    async with db.transaction(workspace) as session:
        row = await repo.insert(session, {**data, "ws": workspace, "user": actor})
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="inventory.supplier_created",
            trace_id=trace_id,
            entity_type="supplier",
            entity_id=str(row["id"]),
            after=data,
        )
    return row


async def update(db, workspace, actor, trace_id, supplier_id, patch: dict):
    """patch: the fields sent (exclude_unset) including the required revision."""
    changes = {k: v for k, v in patch.items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with db.transaction(workspace) as session:
        before = await repo.lock(session, workspace, supplier_id)
        if before is None:
            raise AppError(404, "NOT_FOUND", "Supplier was not found.")
        if before["revision"] != patch["revision"]:
            raise AppError(
                409, "REVISION_CONFLICT", "Supplier changed. Refresh before trying again."
            )
        row = await repo.update(session, workspace, supplier_id, changes)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="inventory.supplier_updated",
            trace_id=trace_id,
            entity_type="supplier",
            entity_id=str(supplier_id),
            before={k: before[k] for k in changes},
            after=changes,
        )
    return row
