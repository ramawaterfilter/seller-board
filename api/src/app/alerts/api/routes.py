"""Alerts API (WP-17; SCR-076, SCR-077). Reads need profit.read; running checks, resolving
and routing changes need alerts.manage (CSRF, demo read-only, audit, revisions)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.alerts.api.schemas import Resolve, ResolveAll, RulePatch
from app.alerts.service import alerts as service
from app.alerts.service import rules as rules_service
from app.platform.http.deps import database, require_permission, selected_workspace
from app.platform.http.report_query import Filters

router = APIRouter(tags=["alerts"])
READ = require_permission("profit.read", product="*", market="*")
MANAGE = require_permission("alerts.manage", product="*", market="*")
RULE_FIELDS = (
    "rule_type",
    "label",
    "category",
    "priority",
    "params",
    "dedup_ttl_hours",
    "escalate_after_hours",
    "channels",
    "recipients",
    "excluded_products",
    "excluded_stores",
    "enabled",
    "revision",
)


@router.post("/alerts/run")
async def run_checks(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    return await service.run_checks(
        database(request), workspace, user["id"], request.state.trace_id, f
    )


@router.get("/alerts")
async def list_alerts(
    request: Request,
    status: Literal["open", "resolved", "all"] = "open",
    priority: str = "",
    rule_type: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await service.list_alerts(database(request), workspace, status, priority, rule_type)


@router.post("/alerts/{alert_id}/resolve")
async def resolve(
    alert_id: UUID,
    body: Resolve,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    await service.resolve(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        alert_id,
        body.revision,
        body.comment,
    )
    return {"id": alert_id, "resolved": True}


@router.post("/alerts/resolve-all")
async def resolve_all(
    body: ResolveAll, request: Request, workspace=Depends(selected_workspace), user=Depends(MANAGE)
):
    n = await service.resolve_all(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        body.rule_type,
        body.comment,
    )
    return {"resolved": n}


@router.get("/alert-rules")
async def list_rules(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    rules, users = await rules_service.list_rules(database(request), workspace)
    return {
        "items": [{k: r[k] for k in RULE_FIELDS} for r in rules.values()],
        "users": [dict(u) for u in users],
        "email_configured": False,
    }


@router.patch("/alert-rules/{rule_type}")
async def update_rule(
    rule_type: str,
    body: RulePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    r = await rules_service.update_rule(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        rule_type,
        body.model_dump(exclude_unset=True),
    )
    return {k: r[k] for k in RULE_FIELDS}
