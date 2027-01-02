"""Fulfilment profiles, store shipping policy and payment-fee rules (WP-13 / WP-35)."""

from uuid import UUID

from app.costing.api.common import READ, WRITE, money, rate
from app.costing.api.schemas import PolicyPatch, ProfileBody, ProfilePatch, RuleBody, RulePatch
from app.costing.service import fulfilment as service
from app.costing.service import stores
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Query, Request

router = APIRouter(tags=["costing"])


def profile_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "variant_id",
            "kind",
            "name",
            "first_x",
            "starts_on",
            "ends_on",
            "revision",
            "updated_at",
        )
    }
    out.update({k: money(row[k], row["currency"]) for k in service.PROFILE_MONEY})
    return out


def rule_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "payment_method",
            "gateway",
            "name",
            "mode",
            "starts_on",
            "ends_on",
            "revision",
            "updated_at",
        )
    }
    out.update({k: rate(row[k]) for k in ("platform_pct", "gateway_pct")})
    out["fixed_fee"] = money(row["fixed_fee"], row["currency"])
    return out


@router.get("/fulfilment-profiles")
async def list_profiles(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows, policies = await service.list_profiles(database(request), workspace)
    return {"items": [profile_out(r) for r in rows], "stores": [dict(p) for p in policies]}


@router.post("/fulfilment-profiles", status_code=201)
async def create_profile(
    body: ProfileBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    row = await service.create_profile(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )
    return profile_out(row)


@router.patch("/fulfilment-profiles/{profile_id}")
async def update_profile(
    profile_id: UUID,
    body: ProfilePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.update_profile(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        profile_id,
        body.model_dump(exclude_unset=True),
    )
    return profile_out(row)


@router.delete("/fulfilment-profiles/{profile_id}", status_code=204)
async def delete_profile(
    profile_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await service.delete_profile(
        database(request), workspace, user["id"], request.state.trace_id, profile_id, revision
    )


@router.patch("/stores/{store_id}/shipping-policy")
async def shipping_policy(
    store_id: UUID,
    body: PolicyPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await stores.set_shipping_policy(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        store_id,
        body.revision,
        body.shipping_policy,
    )


@router.get("/payment-fee-rules")
async def list_rules(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    rows = await service.list_rules(database(request), workspace)
    return {"items": [rule_out(r) for r in rows]}


@router.post("/payment-fee-rules", status_code=201)
async def create_rule(
    body: RuleBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    row = await service.create_rule(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )
    return rule_out(row)


@router.patch("/payment-fee-rules/{rule_id}")
async def update_rule(
    rule_id: UUID,
    body: RulePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.update_rule(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        rule_id,
        body.model_dump(exclude_unset=True),
    )
    return rule_out(row)


@router.delete("/payment-fee-rules/{rule_id}", status_code=204)
async def delete_rule(
    rule_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await service.delete_rule(
        database(request), workspace, user["id"], request.state.trace_id, rule_id, revision
    )
