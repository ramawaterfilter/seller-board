"""SCR-130 data freshness & completeness bar (F-B14, REQ-081, WP-34). Same filters, auth and
store scope as /profit/summary: stores outside the caller's profit.read scope are absent, so
a caller without scope gets an empty, 'fresh' result."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request

from app.platform.http.deps import current_user, database, selected_workspace
from app.platform.http.report_query import Filters, money, ratio
from app.reporting.service import missing
from app.reporting.service import quality as svc

router = APIRouter(tags=["data quality"])


@router.get("/data-quality")
async def data_quality(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    currency, start, end, found = await svc.data_quality(
        database(request), workspace, user["id"], f
    )
    checks = [
        c | {"amount": money(c["amount"], currency, []), "share": ratio(c["share"])}
        for c in found["checks"]
    ]
    status = (
        "error"
        if any(c["severity"] == "error" for c in checks)
        else "issues"
        if checks
        else "fresh"
    )
    return {
        "status": status,
        "issue_count": len(checks),
        "from": start,
        "to": end,
        "currency": currency,
        "checks": checks,
        "sources": found["sources"],
    }


@router.get("/data-quality/items")
async def data_quality_items(
    request: Request,
    f: Annotated[Filters, Depends()],
    kind: Literal["cogs", "courier", "payment_fees"],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """Missing data panel: the products / orders behind the cogs, courier and payment-fee checks
    (first 500; `total` is the full count)."""
    body = await missing.data_quality_items(database(request), workspace, user["id"], f, kind)
    for row in body["items"]:
        if "fee" in row:
            row["fee"] = money(row["fee"], body["currency"], [])
    return body
