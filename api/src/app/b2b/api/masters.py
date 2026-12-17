"""B2B masters API (WP-31 slice 31a; SCR-122, F-M01): form lookups, customers (GSTIN / PAN masked
unless the caller holds tax.identifier.read), territories, salespeople and price lists (REQ-106:
ex-GST list prices per product and minimum quantity; invoice entry fills an empty list price;
CSV import validate_only -> commit)."""

from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.b2b.api.common import READ, WRITE
from app.b2b.api.schemas import (
    QTY,
    CustomerBody,
    CustomerPatch,
    NamedBody,
    PriceListBody,
    PriceListImportBody,
    PriceListUpdate,
)
from app.b2b.service import masters, price_imports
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


def _price_list(body: PriceListBody) -> dict:
    return body.model_dump() | {"items": [it.model_dump() for it in body.items]}


@router.get("/price-lists")
async def list_price_lists(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await run_read(
        request, workspace, lambda c: {"items": masters.list_price_lists(c, workspace)}
    )


@router.get("/price-lists/quote")
async def quote_price(
    request: Request,
    customer_id: UUID,
    variant_id: UUID,
    doc_date: date,
    qty: Annotated[str, Query(pattern=QTY)] = "1",
    currency: Annotated[str, Query(pattern=r"^[A-Z]{3}$")] = "INR",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """The list price invoice entry fills for an empty line (null when no tier applies)."""
    return await run_read(
        request,
        workspace,
        lambda c: masters.quote_for(
            c, workspace, customer_id, variant_id, Decimal(qty), doc_date, currency
        ),
    )


@router.post("/price-lists/import")
async def import_price_lists(
    body: PriceListImportBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """validate_only writes nothing (not even audit); commit puts lists / tiers, one audit row."""
    data = body.model_dump()

    def go(c):
        return price_imports.run(
            c,
            workspace,
            user["id"],
            data["legal_entity_id"],
            data["file_name"],
            data["content"],
            data["mode"],
        )

    if body.mode == "validate_only":
        return await run_read(request, workspace, go)
    return await run_write(
        request,
        workspace,
        user,
        go,
        "b2b.price_list_imported",
        "price_list_import",
        after={"file_name": data["file_name"], "legal_entity_id": data["legal_entity_id"]},
    )


@router.get("/price-lists/import")
async def price_import_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return await run_read(
        request,
        workspace,
        lambda c: {
            "items": price_imports.history(c, workspace),
            "template": price_imports.TEMPLATE,
        },
    )


@router.post("/price-lists", status_code=201)
async def create_price_list(
    body: PriceListBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = _price_list(body)
    return await run_write(
        request,
        workspace,
        user,
        lambda c: masters.create_price_list(c, workspace, user["id"], data),
        "b2b.price_list_created",
        "b2b_price_list",
        after={"code": data["code"], "items": len(data["items"])},
    )


@router.put("/price-lists/{price_list_id}")
async def update_price_list(
    price_list_id: UUID,
    body: PriceListUpdate,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = _price_list(body)
    return await run_write(
        request,
        workspace,
        user,
        lambda c: masters.update_price_list(c, workspace, price_list_id, data),
        "b2b.price_list_updated",
        "b2b_price_list",
        entity_id=price_list_id,
        after={"code": data["code"], "items": len(data["items"])},
    )


@router.delete("/price-lists/{price_list_id}", status_code=204)
async def delete_price_list(
    price_list_id: UUID,
    revision: int,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await run_write(
        request,
        workspace,
        user,
        lambda c: masters.delete_price_list(c, workspace, price_list_id, revision),
        "b2b.price_list_deleted",
        "b2b_price_list",
        entity_id=price_list_id,
    )
