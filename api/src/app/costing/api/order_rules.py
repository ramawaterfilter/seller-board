"""Order inclusion rules and return cost profiles (WP-35, replica M5d)."""

from uuid import UUID

from app.costing.api.common import READ, WRITE, money
from app.costing.api.schemas import InclusionBody, InclusionPatch, ReturnBody, ReturnPatch
from app.costing.service import order_rules as service
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Query, Request

router = APIRouter(tags=["costing"])


def return_out(row, surcharges: list[dict]) -> dict:
    out = {k: row[k] for k in ("id", "store_id", "name", "starts_on", "ends_on", "revision")}
    out.update({k: money(row[k], row["currency"]) for k in service.RETURN_MONEY})
    out["surcharges"] = [
        {"country": s["country"], "amount": money(s["amount"], s["currency"])} for s in surcharges
    ]
    return out


@router.get("/order-inclusion-rules")
async def list_inclusion_rules(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows, seen = await service.list_inclusion_rules(database(request), workspace)
    return {
        "items": [dict(r) for r in rows],
        "observed": {k: sorted(v or []) for k, v in seen.items()},
    }


@router.post("/order-inclusion-rules", status_code=201)
async def create_inclusion_rule(
    body: InclusionBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.create_inclusion_rule(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )
    return dict(row)


@router.patch("/order-inclusion-rules/{rule_id}")
async def update_inclusion_rule(
    rule_id: UUID,
    body: InclusionPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.update_inclusion_rule(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        rule_id,
        body.model_dump(exclude_unset=True),
    )
    return dict(row)


@router.delete("/order-inclusion-rules/{rule_id}", status_code=204)
async def delete_inclusion_rule(
    rule_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await service.delete_inclusion_rule(
        database(request), workspace, user["id"], request.state.trace_id, rule_id, revision
    )


@router.get("/return-cost-profiles")
async def list_return_profiles(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows, extra = await service.list_return_profiles(database(request), workspace)
    return {"items": [return_out(r, extra.get(r["id"], [])) for r in rows]}


@router.post("/return-cost-profiles", status_code=201)
async def create_return_profile(
    body: ReturnBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row, surcharges = await service.create_return_profile(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.model_dump(exclude={"surcharges"}),
        [s.model_dump() for s in body.surcharges],
    )
    return return_out(row, surcharges)


@router.patch("/return-cost-profiles/{profile_id}")
async def update_return_profile(
    profile_id: UUID,
    body: ReturnPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row, surcharges = await service.update_return_profile(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        profile_id,
        body.model_dump(exclude_unset=True),
    )
    return return_out(row, surcharges)


@router.delete("/return-cost-profiles/{profile_id}", status_code=204)
async def delete_return_profile(
    profile_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await service.delete_return_profile(
        database(request), workspace, user["id"], request.state.trace_id, profile_id, revision
    )
