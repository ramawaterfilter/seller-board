"""Fee-code classification (WP-07, SCR-032)."""

from uuid import UUID

from app.costing.api.common import READ, WRITE, money
from app.costing.api.schemas import TaxonomyPatch
from app.costing.service import fees as service
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Request

router = APIRouter(tags=["costing"])


@router.get("/fee-taxonomy")
async def fee_taxonomy(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    timezone, rows = await service.taxonomy(database(request), workspace)
    items: dict = {}
    for r in rows:  # one row per fee code and currency -> one item with per-currency totals
        item = items.setdefault(
            r["id"],
            {
                "id": r["id"],
                "channel": r["channel"],
                "fee_code": r["fee_code"],
                "pnl_line": r["pnl_line"],
                "revision": r["revision"],
                "first_seen_at": r["first_seen_at"],
                "classified_at": r["classified_at"],
                "events": 0,
                "totals": [],
                "last_posted": None,
            },
        )
        item["events"] += int(r["events"])
        if r["currency"]:
            item["totals"].append(money(r["amount"], r["currency"]))
            item["last_posted"] = max(filter(None, [item["last_posted"], r["last_posted"]]))
    return {
        "items": list(items.values()),
        "pnl_lines": list(service.PNL_LINES),
        "timezone": timezone,
    }


@router.patch("/fee-taxonomy/{taxonomy_id}")
async def classify_fee(
    taxonomy_id: UUID,
    body: TaxonomyPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await service.classify(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        taxonomy_id,
        body.revision,
        body.pnl_line,
    )
