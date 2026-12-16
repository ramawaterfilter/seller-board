"""Per-product planning settings (SCR-137): revisioned upsert, audited."""

from decimal import Decimal

from app.errors import AppError
from app.inventory.repo import settings as repo
from app.platform.audit import append_audit


async def get(db, workspace, variant_id):
    """The stored settings row, or None when the product has none yet (404 when unknown)."""
    async with db.transaction(workspace) as session:
        known = await repo.variant_exists(session, workspace, variant_id)
        row = await repo.get(session, workspace, variant_id)
    if not known:
        raise AppError(404, "NOT_FOUND", "Product was not found.")
    return row


async def save(db, workspace, actor, trace_id, variant_id, data: dict):
    """data: the request body (revision None = first save); amounts are decimal strings."""
    revision = data.pop("revision")
    weights = [Decimal(w) for w in data["weights"]]
    if any(w < 0 for w in weights) or sum(weights) != 1:
        raise AppError(422, "VALIDATION_ERROR", "Velocity weights must be >= 0 and add up to 1.")
    data.update(
        growth_pct=Decimal(data["growth_pct"]), season=Decimal(data["season"]), weights=weights
    )
    if data["season"] <= 0:
        raise AppError(422, "VALIDATION_ERROR", "Seasonality must be above zero.")
    async with db.transaction(workspace) as session:
        if not await repo.variant_exists(session, workspace, variant_id):
            raise AppError(404, "NOT_FOUND", "Product was not found.")
        if data["supplier_id"]:
            if not await repo.supplier_exists(session, workspace, data["supplier_id"]):
                raise AppError(404, "NOT_FOUND", "Supplier was not found.")
        current = await repo.lock_revision(session, workspace, variant_id)
        if current != revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Settings changed. Refresh before trying again."
            )
        row = await repo.upsert(session, {**data, "ws": workspace, "v": variant_id, "user": actor})
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="inventory.product_settings_saved",
            trace_id=trace_id,
            entity_type="product_setting",
            entity_id=str(variant_id),
            after={k: str(v) for k, v in data.items()},
        )
    return row
