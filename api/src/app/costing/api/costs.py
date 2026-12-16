"""Products & COGS completion API (WP-09; SCR-022..025, REQ-023, REQ-025..027, REQ-166) and the
store refund settings (WP-07; CALC-009 / CALC-082). costing.read reads, costing.write writes
(CSRF, demo read-only, revisions, audit). A feed is fetched only on request ("Run now");
scheduled runs wait for the background worker."""

from uuid import UUID

from app.costing.api.common import READ, WRITE, money
from app.costing.api.schemas import (
    Bundle,
    Elements,
    FeedBody,
    FeedPatch,
    ImportBody,
    RefundSettings,
)
from app.costing.service import costs, stores
from app.costing.service import feeds as feed_service
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

router = APIRouter(tags=["costing"])


@router.get("/landed-cost")
async def landed(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    rows = await costs.landed(database(request), workspace)
    return {
        "items": [
            r
            | {
                "unit_cost": money(r["unit_cost"], r["currency"]),
                "units_received": None
                if r["units_received"] is None
                else format(r["units_received"], "f"),
                "elements": [
                    e | {"amount": money(e["amount"], e["currency"])} for e in r["elements"]
                ],
            }
            for r in rows
        ]
    }


@router.put("/cost-batches/{batch_id}/elements")
async def put_elements(
    batch_id: UUID,
    body: Elements,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    data["elements"] = [e.model_dump() for e in body.elements]
    out = await costs.put_elements(
        database(request), workspace, user["id"], request.state.trace_id, batch_id, data
    )
    return out | {"unit_cost": format(out["unit_cost"], "f")}


@router.get("/bundles")
async def bundles(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    rows = await costs.bundles(database(request), workspace)
    return {
        "items": [
            b
            | {
                "unit_cost": money(b["unit_cost"], b["currency"]) if b["currency"] else None,
                "components": [
                    c
                    | {
                        "units": format(c["units"], "f"),
                        "unit_cost": money(c["unit_cost"], c["currency"])
                        if c["currency"]
                        else None,
                    }
                    for c in b["components"]
                ],
            }
            for b in rows
        ]
    }


@router.put("/bundles/{variant_id}")
async def put_bundle(
    variant_id: UUID,
    body: Bundle,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    comps = [c.model_dump() for c in body.components]
    return await costs.put_bundle(
        database(request), workspace, user["id"], request.state.trace_id, variant_id, comps
    )


@router.get("/cost-import")
async def import_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows = await costs.imports(database(request), workspace)
    return {"items": rows, "columns": ["sku", "receipt_date", "unit_cost", "currency", "comment"]}


@router.post("/cost-import")
async def run_import(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await costs.import_file(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.file_name,
        body.content,
        body.mode,
    )


@router.get("/cost-export")
async def export(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    body = await costs.export(database(request), workspace)
    return Response(
        "\ufeff" + body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="product-costs.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/cogs-feeds")
async def feeds(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return {"items": await feed_service.list_feeds(database(request), workspace)}


@router.post("/cogs-feeds", status_code=201)
async def add_feed(
    body: FeedBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await feed_service.add(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )


@router.patch("/cogs-feeds/{feed_id}")
async def patch_feed(
    feed_id: UUID,
    body: FeedPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await feed_service.patch(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        feed_id,
        body.revision,
        body.model_dump(exclude_unset=True, exclude={"revision"}),
    )


@router.post("/cogs-feeds/{feed_id}/run")
async def run_feed(
    feed_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """Fetch now (SSRF-checked) and apply through the same validation as an upload."""
    return await feed_service.run_now(
        database(request), workspace, user["id"], request.state.trace_id, feed_id
    )


@router.put("/stores/{store_id}/refund-settings")
async def refund_settings(
    store_id: UUID,
    body: RefundSettings,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """CALC-082 booking period and CALC-009 COGS restoration for one store."""
    return await stores.set_refund_settings(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        store_id,
        body.revision,
        body.model_dump(exclude={"revision"}),
    )
