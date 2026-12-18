"""Map an unmatched channel SKU to a product (owner request 2026-12-18; spec §4.2: SKU_UNMAPPED
is never guessed, so a person maps it). Adds a manual cost.sku_map row valid from the start of
time, then replays the store's orders carrying that SKU from raw so their lines get the product
(ledger revision 'replay'; a closed month posts its difference to the first open month,
REQ-174). Audited in the same transaction."""

from app.costing.repo import products
from app.errors import AppError
from app.ingestion.service import shopify_normalize
from app.platform.audit import append_audit


async def map_sku(db, workspace, actor, trace_id, store_id, channel_sku: str, variant_id) -> dict:
    async with db.transaction(workspace) as session:
        target = await products.variant(session, workspace, variant_id)
        if target is None or not await products.store_exists(session, workspace, store_id):
            raise AppError(404, "NOT_FOUND", "Product or store was not found.")
        params = {"ws": workspace, "s": store_id, "v": variant_id, "k": channel_sku}
        row_id = await session.run_sync(
            lambda c: products.add_sku_map(c, params | {"gid": None, "by": "manual"})
        )
        if row_id is None:
            raise AppError(409, "SKU_ALREADY_MAPPED", "This SKU is already mapped for the store.")
        orders = await session.run_sync(
            lambda c: shopify_normalize.rematch(c, workspace, store_id, {channel_sku})
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="sku.mapped",
            trace_id=trace_id,
            entity_type="sku_map",
            entity_id=str(row_id),
            after={"channel_sku": channel_sku, "to": target["variant_sku"], "orders": orders},
        )
    return {
        "id": str(row_id),
        "store_id": str(store_id),
        "channel_sku": channel_sku,
        "variant_id": str(variant_id),
        "orders_rematched": orders,
    }
