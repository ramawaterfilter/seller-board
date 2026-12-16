"""SCR-130 data freshness & completeness bar (F-B14, REQ-081, WP-34). Same filters, auth and
store scope as /profit/summary: stores outside the caller's profit.read scope are absent, so
a caller without scope gets an empty, 'fresh' result."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.platform.http.deps import current_user, database, selected_workspace
from app.platform.http.report_query import Filters, money, ratio
from app.profit.service import report
from app.reporting.service import quality as svc

router = APIRouter(tags=["data quality"])


@router.get("/data-quality")
async def data_quality(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        first = report.first_day(conn, workspace, stores)
        start, end = report.resolve_period(f.period, today, first, f.start, f.end)
        found = svc.quality(conn, workspace, stores, currency, start, end)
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

    async with database(request).transaction(workspace) as session:
        return await session.run_sync(build)
