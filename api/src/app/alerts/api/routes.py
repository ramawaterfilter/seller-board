"""Alerts API (WP-17; SCR-076, SCR-077). Reads need profit.read; running checks, resolving
and routing changes need alerts.manage (CSRF, demo read-only, audit, revisions)."""

import json
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.alerts.domain import engine
from app.alerts.service import checks
from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.api.routes import Filters  # shared report filter parameters
from app.profit.service import report
from app.workspace.api.deps import database, require_permission, selected_workspace

router = APIRouter(tags=["alerts"])
READ = require_permission("profit.read", product="*", market="*")
MANAGE = require_permission("alerts.manage", product="*", market="*")


@router.post("/alerts/run")
async def run_checks(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        return checks.run(conn, workspace, stores, currency, today, datetime.now(UTC))

    async with database(request).transaction(workspace) as session:
        result = await session.run_sync(build)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="alerts.checks_run",
            trace_id=request.state.trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after=result,
        )
    return result


@router.get("/alerts")
async def list_alerts(
    request: Request,
    status: Literal["open", "resolved", "all"] = "open",
    priority: str = "",
    rule_type: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    async with database(request).transaction(workspace) as session:
        rules = await session.run_sync(lambda conn: checks.rules(conn, workspace))
        rows = (
            (
                await session.execute(
                    text("""
            SELECT a.id, a.rule_type, a.priority, a.description, a.comment, a.raised_at,
                   a.resolved_at, a.delivered, a.revision, a.entity_ref, s.name AS store,
                   v.variant_sku AS sku
            FROM alert.alert a LEFT JOIN ws.store s ON s.id = a.store_id
            LEFT JOIN cost.product_variant v ON v.id = a.variant_id
            WHERE a.workspace_id = :ws
              AND (:status = 'all' OR (:status = 'open') = (a.resolved_at IS NULL))
              AND (:priority = '' OR a.priority = :priority)
              AND (:type = '' OR a.rule_type = :type)
            ORDER BY (a.resolved_at IS NULL) DESC, a.priority, a.raised_at DESC LIMIT 500"""),
                    {"ws": workspace, "status": status, "priority": priority, "type": rule_type},
                )
            )
            .mappings()
            .all()
        )
        tz = (
            await session.execute(
                text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
            )
        ).scalar_one()
        counts = (
            await session.execute(
                text("""
            SELECT rule_type, priority, count(*) FROM alert.alert
            WHERE workspace_id = :ws AND resolved_at IS NULL GROUP BY 1, 2"""),
                {"ws": workspace},
            )
        ).all()
    now = datetime.now(UTC)
    items = []
    for r in rows:
        rule = rules.get(r["rule_type"])
        items.append(
            {
                **{
                    k: r[k]
                    for k in (
                        "id",
                        "rule_type",
                        "priority",
                        "description",
                        "comment",
                        "raised_at",
                        "resolved_at",
                        "delivered",
                        "revision",
                        "store",
                        "sku",
                    )
                },
                "category": rule["category"] if rule else "system",
                "label": rule["label"] if rule else r["rule_type"],
                "escalated": r["resolved_at"] is None
                and engine.escalated(
                    r["priority"], r["raised_at"], now, rule["escalate_after_hours"] if rule else 24
                ),
            }
        )
    by_category: dict = {}
    for rule_type, prio, n in counts:
        cat = rules.get(rule_type, {"category": "system"})["category"]
        by_category.setdefault(cat, {"major": 0, "minor": 0})[prio] += n
    return {"items": items, "open_by_category": by_category, "timezone": tz}


class Resolve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    comment: str | None = Field(default=None, max_length=500)


@router.post("/alerts/{alert_id}/resolve")
async def resolve(
    alert_id: UUID,
    body: Resolve,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("""
            SELECT revision, resolved_at FROM alert.alert WHERE id = :id AND workspace_id = :ws
            FOR UPDATE"""),
                    {"id": alert_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AppError(404, "NOT_FOUND", "Alert was not found.")
        if row["revision"] != body.revision or row["resolved_at"] is not None:
            raise AppError(409, "REVISION_CONFLICT", "Alert changed. Refresh before trying again.")
        await session.execute(
            text("""
            UPDATE alert.alert SET resolved_at = now(), resolved_by = :user, comment = :c,
              revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
            {"user": user["id"], "c": body.comment, "id": alert_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="alerts.resolved",
            trace_id=request.state.trace_id,
            entity_type="alert",
            entity_id=str(alert_id),
            after={"comment": body.comment},
        )
    return {"id": alert_id, "resolved": True}


class ResolveAll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_type: str | None = None
    comment: str | None = Field(default=None, max_length=500)


@router.post("/alerts/resolve-all")
async def resolve_all(
    body: ResolveAll, request: Request, workspace=Depends(selected_workspace), user=Depends(MANAGE)
):
    async with database(request).transaction(workspace) as session:
        n = (
            await session.execute(
                text("""
            UPDATE alert.alert SET resolved_at = now(), resolved_by = :user, comment = :c,
              revision = revision + 1
            WHERE workspace_id = :ws AND resolved_at IS NULL
              AND (CAST(:t AS text) IS NULL OR rule_type = :t)"""),
                {"user": user["id"], "c": body.comment, "ws": workspace, "t": body.rule_type},
            )
        ).rowcount
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="alerts.resolved_all",
            trace_id=request.state.trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after={"count": n, "rule_type": body.rule_type},
        )
    return {"resolved": n}


@router.get("/alert-rules")
async def list_rules(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        rules = await session.run_sync(lambda conn: checks.rules(conn, workspace))
        users = (
            (
                await session.execute(
                    text("""
            SELECT DISTINCT u.id, u.display_name FROM ws.permission_scope p
            JOIN ws."user" u ON u.id = p.user_id
            WHERE p.workspace_id = :ws AND u.status = 'active' ORDER BY u.display_name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    keys = (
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
    return {
        "items": [{k: r[k] for k in keys} for r in rules.values()],
        "users": [dict(u) for u in users],
        "email_configured": False,
    }


class RulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int | None = None  # None = first change from the default
    enabled: bool | None = None
    priority: Literal["major", "minor"] | None = None
    params: dict[str, int | str] | None = None
    dedup_ttl_hours: int | None = Field(default=None, ge=1, le=720)
    escalate_after_hours: int | None = Field(default=None, ge=1, le=720)
    channels: list[Literal["in_app", "email"]] | None = Field(default=None, min_length=1)
    recipients: list[UUID] | None = Field(default=None, max_length=50)
    excluded_products: list[UUID] | None = Field(default=None, max_length=500)
    excluded_stores: list[UUID] | None = Field(default=None, max_length=100)


@router.patch("/alert-rules/{rule_type}")
async def update_rule(
    rule_type: str,
    body: RulePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    if rule_type not in engine.RULES:
        raise AppError(404, "NOT_FOUND", "Unknown alert rule.")
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    if "params" in changes:
        allowed = set(engine.RULES[rule_type][2])
        if set(changes["params"]) - allowed:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                f"Allowed parameters: {', '.join(sorted(allowed)) or 'none'}.",
            )
        changes["params"] = json.dumps(changes["params"])
    if "channels" in changes:
        changes["channels"] = sorted(set(changes["channels"]))
    async with database(request).transaction(workspace) as session:
        current = (
            await session.execute(
                text("""
            SELECT revision FROM alert.alert_rule WHERE workspace_id = :ws AND rule_type = :t
            FOR UPDATE"""),
                {"ws": workspace, "t": rule_type},
            )
        ).scalar_one_or_none()
        if current != body.revision:
            raise AppError(409, "REVISION_CONFLICT", "Rule changed. Refresh before trying again.")
        category, priority, params, _ = engine.RULES[rule_type]
        if current is None:
            await session.execute(
                text("""
                INSERT INTO alert.alert_rule (workspace_id, rule_type, category, priority, params,
                  revision)
                VALUES (:ws, :t, :c, :p, CAST(:params AS jsonb), 0)"""),
                {
                    "ws": workspace,
                    "t": rule_type,
                    "c": category,
                    "p": priority,
                    "params": json.dumps(params),
                },
            )
        sets = ", ".join(
            f"{k} = CAST(:{k} AS jsonb)" if k == "params" else f"{k} = :{k}" for k in changes
        )
        await session.execute(
            text(f"""
            UPDATE alert.alert_rule SET {sets}, revision = revision + 1, updated_at = now()
            WHERE workspace_id = :ws AND rule_type = :t"""),
            {**changes, "ws": workspace, "t": rule_type},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="alerts.rule_updated",
            trace_id=request.state.trace_id,
            entity_type="alert_rule",
            entity_id=rule_type,
            after={k: str(v) for k, v in changes.items()},
        )
        rules = await session.run_sync(lambda conn: checks.rules(conn, workspace))
    r = rules[rule_type]
    return {
        k: r[k]
        for k in (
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
    }
