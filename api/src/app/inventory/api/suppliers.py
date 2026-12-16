"""Suppliers (SCR-062)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.inventory.api.common import READ, WRITE
from app.inventory.api.schemas import SupplierBody, SupplierPatch
from app.inventory.service import suppliers as service
from app.platform.http.deps import database, selected_workspace

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("/suppliers")
async def list_suppliers(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows = await service.list_suppliers(database(request), workspace)
    return {"items": [dict(r) for r in rows]}


@router.post("/suppliers", status_code=201)
async def create_supplier(
    body: SupplierBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    row = await service.create(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )
    return dict(row)


@router.patch("/suppliers/{supplier_id}")
async def update_supplier(
    supplier_id: UUID,
    body: SupplierPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.update(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        supplier_id,
        body.model_dump(exclude_unset=True),
    )
    return dict(row)
