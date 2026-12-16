"""Sign-in, MFA verification, the signed-in identity and logout."""

from app.errors import AppError
from app.platform.http.deps import (
    COOKIE_NAME,
    auth_service,
    check_origin,
    csrf_protected,
    current_user,
    database,
    rate_limit,
    selected_workspace,
)
from app.workspace.api.schemas import LoginRequest, VerifyRequest
from app.workspace.service import account
from app.workspace.service.session import csrf_token
from fastapi import APIRouter, Depends, Request, Response

router = APIRouter(tags=["authentication"])


@router.post("/auth/login")
async def login(body: LoginRequest, request: Request, response: Response):
    check_origin(request)
    await rate_limit(request, email=body.email)
    result = await auth_service(request).login(
        body.email.strip(),
        body.password.get_secret_value(),
        body.method,
        request.state.trace_id,
        request.cookies.get(COOKIE_NAME),
    )
    if isinstance(result, AppError):
        raise result
    if isinstance(result, str):
        return authenticated_response(request, response, result)
    return result


@router.post("/auth/mfa/verify")
async def verify(body: VerifyRequest, request: Request, response: Response):
    check_origin(request)
    await rate_limit(request)
    result = await auth_service(request, require_secrets=True).verify(
        body.challenge_id,
        body.code.get_secret_value(),
        request.state.trace_id,
        request.cookies.get(COOKIE_NAME),
    )
    if isinstance(result, AppError):
        raise result
    return authenticated_response(request, response, result)


def authenticated_response(request: Request, response: Response, token: str):
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=7 * 24 * 60 * 60,
        httponly=True,
        secure=request.app.state.settings.env in {"dev", "stage"},
        samesite="lax",
        path="/",
    )
    return {"status": "authenticated", "csrf_token": csrf_token(token)}


@router.get("/me")
async def me(request: Request, user=Depends(current_user)):
    workspaces, workspace_labels = await account.workspaces(database(request), user["id"])
    return {
        **user,
        "workspace_ids": workspaces,
        "workspaces": workspace_labels,
        "csrf_token": csrf_token(request.cookies[COOKIE_NAME]),
    }


@router.get("/auth/permissions")
async def permissions(
    request: Request, workspace=Depends(selected_workspace), user=Depends(current_user)
):
    grants = await account.grants(database(request), workspace, user["id"])
    return {"workspace_id": workspace, "grants": grants}


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, user=Depends(csrf_protected)):
    await account.logout(
        database(request), request.cookies[COOKIE_NAME], user["id"], request.state.trace_id
    )
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        secure=request.app.state.settings.env in {"dev", "stage"},
        httponly=True,
        samesite="lax",
    )
