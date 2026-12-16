from typing import Literal
from uuid import UUID

from app.platform.http.deps import (
    check_origin,
    current_user,
    database,
    rate_limit,
    require_permission,
    selected_workspace,
)
from app.workspace.service import users as service
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr

router = APIRouter(tags=["users and roles"])
MANAGE = require_permission("users.manage", product="*", market="*")
ROLE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}$"


class GrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    function_code: str = Field(min_length=1, max_length=64)
    product_scope: str = Field(default="*", max_length=64)
    market_scope: str = Field(default="*", max_length=64)


class GrantsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_name: str = Field(default="member", min_length=1, max_length=64, pattern=ROLE_PATTERN)
    grants: list[GrantBody] = Field(min_length=1, max_length=50)


class InviteBody(GrantsBody):
    email: str = Field(min_length=3, max_length=254, pattern=service.EMAIL_PATTERN)


class StatusBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "disabled"]


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=16, max_length=256)
    password: SecretStr = Field(min_length=1, max_length=1024)
    display_name: str = Field(min_length=1, max_length=120)


@router.get("/users")
async def users(
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        return {"users": await service.list_users(session, workspace)}


@router.get("/invitations")
async def invitations(
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        return {"invitations": await service.list_invitations(session, workspace)}


@router.post("/invitations", status_code=201)
async def invite(
    body: InviteBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        return await service.create_invitation(
            session,
            workspace=workspace,
            actor_id=user["id"],
            email=body.email,
            role_name=body.role_name,
            grants=[grant.model_dump() for grant in body.grants],
            trace_id=request.state.trace_id,
        )


@router.post("/invitations/{invitation_id}/revoke", status_code=204)
async def revoke(
    invitation_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        await service.revoke_invitation(
            session,
            workspace=workspace,
            actor_id=user["id"],
            invitation_id=invitation_id,
            trace_id=request.state.trace_id,
        )


@router.post("/invitations/accept")
async def accept(body: AcceptBody, request: Request):
    # Unauthenticated by design: possession of the invitation token is the proof.
    check_origin(request)
    await rate_limit(request)
    return await service.accept_invitation(
        database(request),
        token=body.token,
        password=body.password.get_secret_value(),
        display_name=body.display_name.strip(),
        trace_id=request.state.trace_id,
    )


@router.put("/users/{user_id}/grants")
async def grants(
    user_id: UUID,
    body: GrantsBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        return await service.replace_grants(
            session,
            workspace=workspace,
            actor_id=user["id"],
            user_id=user_id,
            role_name=body.role_name,
            grants=[grant.model_dump() for grant in body.grants],
            trace_id=request.state.trace_id,
        )


@router.patch("/users/{user_id}")
async def status(
    user_id: UUID,
    body: StatusBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        return await service.set_user_status(
            session,
            workspace=workspace,
            actor_id=user["id"],
            user_id=user_id,
            status=body.status,
            trace_id=request.state.trace_id,
        )


@router.get("/functions")
async def functions(user=Depends(current_user)):
    return {"functions": list(service.FUNCTION_CODES)}
