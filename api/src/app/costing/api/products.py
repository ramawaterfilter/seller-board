"""Products with COGS coverage (SCR-020) and period-method cost batches (SCR-021; WP-09).
Profit figures are computed on read, so a change applies to the next report request."""

from uuid import UUID

from app.costing.api.common import READ, WRITE, money
from app.costing.api.schemas import BatchBody, BatchPatch, MergeBody, ProductPatch, SkuMapBody
from app.costing.service import merges, sku_maps
from app.costing.service import products as service
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Query, Request

router = APIRouter(tags=["costing"])


def batch_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "variant_id",
            "store_id",
            "method",
            "receipt_date",
            "comment",
            "source",
            "revision",
            "updated_at",
        )
    }
    out["unit_cost"] = money(row["unit_cost"], row["currency"])
    return out


@router.get("/products")
async def products(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    rows, today = await service.list_products(database(request), workspace)
    items = [
        {
            "product_id": r["id"],
            "product_revision": r["product_revision"],
            "variant_id": r["variant_id"],
            "sku": r["variant_sku"],
            "internal_sku": r["internal_sku"],
            "title": r["title"],
            "tags": r["tags"],
            "hidden": r["hidden"],
            "cogs_method": r["cogs_method"],
            "current_unit_cost": money(r["unit_cost"], r["currency"]),
            "current_since": r["receipt_date"],
            "batches": r["batches"],
            "units_sold": int(r["units_sold"]),
            "units_without_cogs": int(r["units_missing"]),
            "cogs_status": service.cogs_status(r),
            "merged_into": r["merge_id"]
            and {
                "variant_id": r["to_variant_id"],
                "sku": r["to_sku"],
                "title": r["to_title"],
                "effective_from": r["effective_from"],
                "revision": r["merge_revision"],
            },
            "merged_from": int(r["merged_from"]),
        }
        for r in rows
    ]
    return {"items": items, "as_of": today}


@router.patch("/products/{product_id}")
async def update_product(
    product_id: UUID,
    body: ProductPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Hide or show a product (SCR-020 display filter; totals unchanged)."""
    row = await service.set_hidden(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        product_id,
        body.revision,
        body.hidden,
    )
    return {"product_id": row["id"], "hidden": row["hidden"], "revision": row["revision"]}


@router.post("/products/sku-map", status_code=201)
async def map_sku(
    body: SkuMapBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """Link an unmatched SKU to a product and re-match the store's past orders carrying it."""
    return await sku_maps.map_sku(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.store_id,
        body.channel_sku,  # exact: ledger SKUs are stored as received
        body.variant_id,
    )


@router.post("/products/variants/{from_variant_id}/merge", status_code=201)
async def merge_variant(
    from_variant_id: UUID,
    body: MergeBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Count a duplicate's sales under the target with the target's COGS, open months only
    (owner decision 2026-12-17; CALC-087, REQ-174). effective_from is set by the server."""
    return await merges.merge(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        from_variant_id,
        body.to_variant_id,
    )


@router.delete("/products/variants/{from_variant_id}/merge", status_code=204)
async def unmerge_variant(
    from_variant_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Undo a merge (soft delete); 422 PERIOD_CLOSED once a month it reaches is closed."""
    await merges.unmerge(
        database(request), workspace, user["id"], request.state.trace_id, from_variant_id, revision
    )


@router.get("/variants/{variant_id}/cost-batches")
async def cost_batches(
    variant_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    variant, rows = await service.variant_batches(database(request), workspace, variant_id)
    return {
        "variant": {
            "id": variant["id"],
            "sku": variant["variant_sku"],
            "title": variant["title"],
            "cogs_method": variant["cogs_method"],
        },
        "items": [batch_out(r) for r in rows],
    }


@router.post("/variants/{variant_id}/cost-batches", status_code=201)
async def create_batch(
    variant_id: UUID,
    body: BatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.create_batch(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        variant_id,
        body.model_dump(),
    )
    return batch_out(row)


@router.patch("/cost-batches/{batch_id}")
async def update_batch(
    batch_id: UUID,
    body: BatchPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.update_batch(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        batch_id,
        body.model_dump(exclude_unset=True),
    )
    return batch_out(row)


@router.delete("/cost-batches/{batch_id}", status_code=204)
async def delete_batch(
    batch_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Soft delete (deleted_at); rows are never removed."""
    await service.delete_batch(
        database(request), workspace, user["id"], request.state.trace_id, batch_id, revision
    )
