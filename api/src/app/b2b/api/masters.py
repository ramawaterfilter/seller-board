"""B2B masters API (WP-31 slice 31a; SCR-122, F-M01): form lookups, customers (GSTIN / PAN masked
unless the caller holds tax.identifier.read), territories and salespeople."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.b2b.api.common import READ, WRITE
from app.b2b.api.schemas import CustomerBody, CustomerPatch, NamedBody
from app.b2b.service import masters
from app.platform.http.deps import database, selected_workspace
from app.platform.http.records import run_read, run_write
from app.workspace.service.rbac import permitted

router = APIRouter(prefix="/b2b", tags=["b2b"])


@router.get("/lookups")
async def lookups(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await run_read(
        request, workspace, lambda c: masters.lookups(c, workspace) | {"user_id": user["id"]}
    )


@router.get("/customers")
async def list_customers(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        unmasked = await permitted(session, user["id"], workspace, "tax.identifier.read", "*", "*")
    return await run_read(
        request,
        workspace,
        lambda c: {"items": masters.list_customers(c, workspace, unmasked), "unmasked": unmasked},
    )


@router.post("/customers", status_code=201)
async def create_customer(
    body: CustomerBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: masters.create_customer(c, workspace, user["id"], data["legal_entity_id"], data),
        "b2b.customer_created",
        "b2b_customer",
        after={"customer_code": data["customer_code"]},
    )


@router.patch("/customers/{customer_id}")
async def update_customer(
    customer_id: UUID,
    body: CustomerPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump(exclude_unset=True)
    data.pop("legal_entity_id", None)
    return await run_write(
        request,
        workspace,
        user,
        lambda c: masters.update_customer(c, workspace, customer_id, data),
        "b2b.customer_updated",
        "b2b_customer",
        entity_id=customer_id,
    )


@router.post("/territories", status_code=201)
async def create_territory(
    body: NamedBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    return await run_write(
        request,
        workspace,
        user,
        lambda c: {"id": masters.create_territory(c, workspace, data)},
        "b2b.territory_created",
        "b2b_territory",
        after={"code": data["code"]},
    )


@router.post("/salespeople", status_code=201)
async def create_salesperson(
    body: NamedBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump() | {"display_name": body.name}
    return await run_write(
        request,
        workspace,
        user,
        lambda c: {"id": masters.create_salesperson(c, workspace, data)},
        "b2b.salesperson_created",
        "b2b_salesperson",
        after={"code": data["code"]},
    )
