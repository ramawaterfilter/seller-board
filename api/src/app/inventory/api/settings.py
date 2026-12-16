"""Per-product planning settings (SCR-137)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.inventory.api.common import READ, WRITE, num
from app.inventory.api.schemas import SettingsBody
from app.inventory.service import settings as service
from app.platform.http.deps import database, selected_workspace

router = APIRouter(prefix="/inventory", tags=["inventory"])
SETTING_PLAIN = (
    "variant_id",
    "supplier_id",
    "mfg_days",
    "ship_days",
    "buffer_days",
    "target_days",
    "safety_stock",
    "moq",
    "carton",
    "pipeline_basis",
    "revision",
)


def setting_out(row) -> dict:
    out = {k: row[k] for k in SETTING_PLAIN}
    out.update(
        growth_pct=num(row["growth_pct"]),
        season=num(row["season"]),
        weights=[num(w) for w in row["weights"]],
    )
    return out


@router.get("/products/{variant_id}/settings")
async def get_settings(
    variant_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    row = await service.get(database(request), workspace, variant_id)
    if row:
        return setting_out(row)
    defaults = SettingsBody().model_dump()
    return {**defaults, "variant_id": variant_id, "revision": None}


@router.put("/products/{variant_id}/settings")
async def put_settings(
    variant_id: UUID,
    body: SettingsBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.save(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        variant_id,
        body.model_dump(),
    )
    return setting_out(row)
