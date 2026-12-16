"""Report catalogue and exports (WP-11 / WP-25; SCR-110): stream, run and keep 30 days, history,
download, and the signed schedule link (no session; the token is the credential)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.errors import AppError
from app.platform.http.deps import database, selected_workspace
from app.platform.http.report_query import Filters
from app.reporting.api.common import READ, SCHEDULE, download
from app.reporting.api.schemas import Format, RunBody
from app.reporting.service import catalogue
from app.reporting.service import exports as service

router = APIRouter(tags=["reporting"])


@router.get("/reports")
async def report_catalogue(user=Depends(READ)):
    return {
        "items": [{"code": k, "title": v[0]} for k, v in catalogue.REPORTS.items()],
        "formats": ["csv", "xlsx", "json", "bundle"],
    }


@router.get("/reports/{code}/export")
async def stream_export(
    code: str,
    request: Request,
    f: Annotated[Filters, Depends()],
    format: Format = "csv",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Download without keeping a copy (works in read-only demo workspaces too)."""
    content, ctype, name = await service.stream(
        database(request), workspace, user["id"], code, f, format
    )
    return download(content, ctype, name)


@router.post("/reports/{code}/run", status_code=201)
async def run_report(
    code: str,
    body: RunBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    """Build and keep an export for 30 days (run history)."""
    f = body.params.filters()
    return await service.run(
        database(request), workspace, user["id"], request.state.trace_id, code, f, body.format
    )


@router.get("/exports")
async def export_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows = await service.history(database(request), workspace)
    return {"items": [dict(r) for r in rows]}


@router.get("/exports/{export_id}")
async def get_export(
    export_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    row = await service.get(database(request), workspace, export_id)
    return download(bytes(row["content"]), row["content_type"], row["file_name"])


@router.get("/exports/shared/{token}")
async def shared_export(token: str, request: Request):
    """Signed private link: no session; the token is the credential (hash compared, expiry
    enforced, schedule must be enabled). Serves that schedule's latest export only."""
    if len(token) < 32 or len(token) > 128:
        raise AppError(404, "NOT_FOUND", "Link was not found or has expired.")
    row = await service.shared(database(request), token, request.state.trace_id)
    return download(bytes(row["content"]), row["content_type"], row["file_name"])
