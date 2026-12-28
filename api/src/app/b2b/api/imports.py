"""B2B invoice import API (WP-31 slice 31a; SCR-126, REQ-109): validate_only, then commit
(drafts only)."""

from fastapi import APIRouter, Depends, Request

from app.b2b.api.common import READ, WRITE
from app.b2b.api.schemas import ImportBody
from app.b2b.service import imports
from app.platform.http.deps import selected_workspace
from app.platform.http.records import run_read, run_write

router = APIRouter(prefix="/b2b", tags=["b2b"])


@router.post("/import")
async def run_import(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """validate_only writes nothing (not even audit); commit writes drafts only."""
    defaults = {
        "legal_entity_id": body.legal_entity_id,
        "warehouse_code": body.warehouse_code,
        "tax_code": body.tax_code,
    }

    def go(c):
        return imports.run(
            c, workspace, user["id"], body.file_name, body.content, body.mode, defaults
        )

    if body.mode == "validate_only":
        return await run_read(request, workspace, go)
    return await run_write(
        request,
        workspace,
        user,
        go,
        "b2b.import_committed",
        "import_batch",
        entity_id=workspace,
    )


@router.get("/import")
async def import_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await run_read(
        request,
        workspace,
        lambda c: {"items": imports.history(c, workspace), "template": imports.TEMPLATE},
    )
