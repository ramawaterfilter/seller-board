"""Alert rule settings (WP-17; SCR-077): defaults from the engine, stored overrides with
revisions (None = still the default). Changes append platform.audit_log."""

import json

from app.alerts.domain import engine
from app.alerts.repo import rules as repo
from app.alerts.service import checks
from app.errors import AppError
from app.platform.audit import append_audit


async def list_rules(db, workspace) -> tuple:
    """-> (rules by rule_type, active users who can receive alerts)."""
    async with db.transaction(workspace) as session:
        rules = await session.run_sync(lambda conn: checks.rules(conn, workspace))
        users = await repo.active_users(session, workspace)
    return rules, users


async def update_rule(db, workspace, user_id, trace_id, rule_type, patch: dict) -> dict:
    """patch: RulePatch dump (exclude_unset); returns the merged rule."""
    if rule_type not in engine.RULES:
        raise AppError(404, "NOT_FOUND", "Unknown alert rule.")
    changes = {k: v for k, v in patch.items() if k != "revision"}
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
    async with db.transaction(workspace) as session:
        current = await repo.lock_revision(session, workspace, rule_type)
        if current != patch.get("revision"):
            raise AppError(409, "REVISION_CONFLICT", "Rule changed. Refresh before trying again.")
        category, priority, params, _ = engine.RULES[rule_type]
        if current is None:
            await repo.insert_default(
                session,
                {
                    "ws": workspace,
                    "t": rule_type,
                    "c": category,
                    "p": priority,
                    "params": json.dumps(params),
                },
            )
        await repo.update(session, workspace, rule_type, changes)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="alerts.rule_updated",
            trace_id=trace_id,
            entity_type="alert_rule",
            entity_id=rule_type,
            after={k: str(v) for k, v in changes.items()},
        )
        rules = await session.run_sync(lambda conn: checks.rules(conn, workspace))
    return rules[rule_type]
