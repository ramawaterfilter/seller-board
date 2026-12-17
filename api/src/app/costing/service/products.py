"""Products with COGS coverage (SCR-020) and manual period-method cost batches (SCR-021; WP-09).
Writes carry the row revision (409 REVISION_CONFLICT when stale), refresh derived bundle
batches (CALC-005) and append platform.audit_log in the same transaction.
Closed months: the cost.cost_batch_period_guard trigger answers 422 PERIOD_CLOSED (REQ-174)."""

from decimal import Decimal

from app.costing.domain import rules
from app.costing.repo import batches, products
from app.costing.service import records
from app.costing.service.costs import refresh_bundles_for
from app.costing.service.stores import workspace_today
from app.errors import AppError
from app.platform.audit import append_audit


def cogs_status(row) -> str:
    if row["unit_cost"] is None:
        return "missing"
    return "partial" if row["units_missing"] else "present"


async def list_products(db, workspace):
    """-> (rows, today in the workspace timezone)."""
    async with db.transaction(workspace) as session:
        today = await workspace_today(session, workspace)
        rows = await products.list_with_cogs(session, workspace, today)
    return rows, today


async def _variant(session, workspace, variant_id) -> dict:
    row = await products.variant(session, workspace, variant_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Product variant was not found.")
    return dict(row)


async def variant_batches(db, workspace, variant_id):
    """-> (variant, batch rows newest first)."""
    async with db.transaction(workspace) as session:
        variant = await _variant(session, workspace, variant_id)
        rows = await batches.for_variant(session, workspace, variant_id)
    return variant, rows


async def _ensure_unique(session, workspace, variant_id, store_id, receipt_date, exclude=None):
    if await batches.exists_on(session, workspace, variant_id, store_id, receipt_date, exclude):
        raise AppError(
            409, "BATCH_EXISTS", "A cost batch already starts on this date for this scope."
        )


async def create_batch(db, workspace, actor, trace_id, variant_id, data: dict):
    async with db.transaction(workspace) as session:
        variant = await _variant(session, workspace, variant_id)
        await records.owned(session, workspace, "ws.store", data["store_id"], "store")
        await _ensure_unique(session, workspace, variant_id, data["store_id"], data["receipt_date"])
        row = await batches.insert_manual(
            session,
            {
                "ws": workspace,
                "v": variant_id,
                "store": data["store_id"],
                "method": variant["cogs_method"],
                "day": data["receipt_date"],
                "cost": Decimal(data["unit_cost"]),
                "currency": data["currency"],
                "comment": data["comment"],
            },
        )
        await session.run_sync(
            lambda c: refresh_bundles_for(c, workspace, variant_id)
        )  # CALC-005 bundles
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="cost_batch.created",
            trace_id=trace_id,
            entity_type="cost_batch",
            entity_id=str(row["id"]),
            after={
                "variant": variant["variant_sku"],
                "receipt_date": str(data["receipt_date"]),
                "unit_cost": data["unit_cost"],
                "currency": data["currency"],
            },
        )
    return row


async def _locked_batch(session, workspace, batch_id, revision: int) -> dict:
    row = await batches.lock(session, workspace, batch_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Cost batch was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Cost batch changed. Refresh before trying again.")
    if row["source"] == "bundle":
        raise AppError(422, "BUNDLE_BATCH_DERIVED", "Bundle costs come from their components.")
    return dict(row)


async def update_batch(db, workspace, actor, trace_id, batch_id, patch: dict):
    revision, changes = records.split_patch(patch)
    if "unit_cost" in changes:
        changes["unit_cost"] = Decimal(changes["unit_cost"])
    async with db.transaction(workspace) as session:
        row = await _locked_batch(session, workspace, batch_id, revision)
        if "receipt_date" in changes:
            await _ensure_unique(
                session,
                workspace,
                row["variant_id"],
                row["store_id"],
                changes["receipt_date"],
                exclude=str(batch_id),
            )
        updated = await batches.update(session, workspace, batch_id, changes)
        await session.run_sync(
            lambda c: refresh_bundles_for(c, workspace, row["variant_id"])
        )  # CALC-005 bundles
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="cost_batch.updated",
            trace_id=trace_id,
            entity_type="cost_batch",
            entity_id=str(batch_id),
            before={k: str(row[k]) for k in changes},
            after={k: str(v) for k, v in changes.items()},
        )
    return updated


async def delete_batch(db, workspace, actor, trace_id, batch_id, revision: int) -> None:
    """Soft delete (deleted_at); rows are never removed."""
    async with db.transaction(workspace) as session:
        row = await _locked_batch(session, workspace, batch_id, revision)
        await batches.soft_delete(session, workspace, batch_id)
        await session.run_sync(
            lambda c: refresh_bundles_for(c, workspace, row["variant_id"])
        )  # CALC-005 bundles
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="cost_batch.deleted",
            trace_id=trace_id,
            entity_type="cost_batch",
            entity_id=str(batch_id),
            before={
                "receipt_date": str(row["receipt_date"]),
                "unit_cost": str(row["unit_cost"]),
                "currency": row["currency"],
            },
        )


PRODUCT_COLUMNS = "id, hidden, revision"


async def set_hidden(
    db, workspace, actor, trace_id, product_id, revision: int, hidden: bool
) -> dict:
    """Hide / show a product with its revision (409 when stale), audited in the same transaction.
    Hiding is a display filter (SCR-020, data dictionary product.hidden): the product leaves product
    tables and data-quality checks; its orders and costs stay in every total."""
    async with db.transaction(workspace) as session:
        before = await records.locked(
            session, workspace, "cost.product", PRODUCT_COLUMNS, product_id, revision
        )
        if before["hidden"] == hidden:
            return before
        return dict(
            await records.patch(
                session,
                trace_id,
                workspace,
                actor,
                "cost.product",
                PRODUCT_COLUMNS,
                product_id,
                {"hidden": hidden},
                before,
                "product.hidden" if hidden else "product.shown",
            )
        )


def hidden_variant_ids(conn, workspace) -> set:
    """For other contexts (reporting data quality): variants of hidden products."""
    return products.hidden_variant_ids(conn, workspace)


# For the ingestion Shopify normaliser (sync, inside its run_sync connection and transaction).
def upsert_product(conn, workspace, key, title):
    return products.upsert_product(conn, workspace, key, title)


def upsert_variant(conn, workspace, product_id, key):
    return products.upsert_variant(conn, workspace, product_id, key)


def fill_barcodes(conn, store_id, channel_sku: str, barcode: str | None) -> None:
    """Shopify barcode -> sku_map EAN / UPC (CALC-087 identifiers); never overwrites a value."""
    ean, upc = rules.barcode_keys(barcode)
    if ean or upc:
        products.fill_barcodes(conn, store_id, channel_sku, ean, upc)


def add_sku_map(conn, params: dict):
    """-> id when added, None when the store already maps that SKU from that date."""
    return products.add_sku_map(conn, params)
