"""Workspace settings, stores, legal entities and brands. Reads need workspace membership,
writes users.manage (CSRF and the demo read-only guard come from require_permission)."""

from uuid import UUID

from app.platform.http.deps import database, require_permission, selected_workspace
from app.workspace.api.schemas import (
    BrandBody,
    BrandPatchBody,
    LegalEntityBody,
    LegalEntityPatchBody,
    SettingsBody,
    StoreBody,
    StorePatchBody,
)
from app.workspace.service import settings as service
from fastapi import APIRouter, Depends, Request

router = APIRouter(tags=["workspace settings"])
MANAGE = require_permission("users.manage", product="*", market="*")


@router.get("/workspace/settings")
async def workspace_settings(request: Request, workspace=Depends(selected_workspace)):
    return await service.get_settings(database(request), workspace)


@router.patch("/workspace/settings")
async def update_workspace_settings(
    body: SettingsBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.update_settings(
        database(request), workspace, user, request.state.trace_id, body
    )


@router.get("/stores")
async def stores(request: Request, workspace=Depends(selected_workspace)):
    return {"stores": await service.list_stores(database(request), workspace)}


@router.post("/stores", status_code=201)
async def create_store(
    body: StoreBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.create_store(
        database(request), workspace, user, request.state.trace_id, body
    )


@router.patch("/stores/{store_id}")
async def update_store(
    store_id: UUID,
    body: StorePatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.update_store(
        database(request), workspace, user, request.state.trace_id, store_id, body
    )


@router.get("/legal-entities")
async def legal_entities(request: Request, workspace=Depends(selected_workspace)):
    return {"legal_entities": await service.list_legal_entities(database(request), workspace)}


@router.post("/legal-entities", status_code=201)
async def create_legal_entity(
    body: LegalEntityBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.create_legal_entity(
        database(request), workspace, user, request.state.trace_id, body
    )


@router.patch("/legal-entities/{entity_id}")
async def update_legal_entity(
    entity_id: UUID,
    body: LegalEntityPatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.update_legal_entity(
        database(request), workspace, user, request.state.trace_id, entity_id, body
    )


@router.get("/brands")
async def brands(request: Request, workspace=Depends(selected_workspace)):
    return {"brands": await service.list_brands(database(request), workspace)}


@router.post("/brands", status_code=201)
async def create_brand(
    body: BrandBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.create_brand(
        database(request), workspace, user, request.state.trace_id, body
    )


@router.patch("/brands/{brand_id}")
async def update_brand(
    brand_id: UUID,
    body: BrandPatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.update_brand(
        database(request), workspace, user, request.state.trace_id, brand_id, body
    )
