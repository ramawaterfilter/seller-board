"""GET /explain/{metric}: calculation lineage drawer (SCR-129, F-B14, REQ-081, WP-34).

Same filters, scope and money wire format as /profit/pnl; read-only.
"""

from typing import Annotated, Literal

from app.errors import AppError
from app.platform.http.deps import current_user, selected_workspace
from app.platform.http.report_query import Filters
from app.profit.api.common import run
from app.profit.service import explain
from fastapi import APIRouter, Depends, Request

router = APIRouter(tags=["lineage"])


@router.get("/explain/{metric}")
async def explain_metric(
    request: Request,
    metric: str,
    f: Annotated[Filters, Depends()],
    basis: Literal["compat", "cm"] = "compat",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    if metric not in explain.METRICS:
        raise AppError(404, "NOT_FOUND", "Unknown metric.")

    return await run(
        request, workspace, lambda conn: explain.drawer(conn, workspace, user, f, metric, basis)
    )
