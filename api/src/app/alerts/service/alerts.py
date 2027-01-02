"""Alert list, resolve and the on-request checks run (WP-17; SCR-076). Writes are
revision-checked and append platform.audit_log in the same transaction."""

from datetime import UTC, datetime

from app.alerts.domain import engine
from app.alerts.repo import alerts as repo
from app.alerts.service import checks
from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.service import report

FIELDS = (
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


async def run_checks(db, workspace, user_id, trace_id, f) -> dict:
    """Run every enabled rule for the filtered stores (POST /alerts/run), audited."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
        )
        scoped = bool(f.entity or f.channel or f.store)  # a filtered run clears only its stores
        return checks.run(
            conn, workspace, stores, currency, today, datetime.now(UTC),
            [s["id"] for s in stores] if scoped else None,
        )  # fmt: skip

    async with db.transaction(workspace) as session:
        result = await session.run_sync(build)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="alerts.checks_run",
            trace_id=trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after=result,
        )
    return result


async def list_alerts(db, workspace, status, priority, rule_type) -> dict:
    async with db.transaction(workspace) as session:
        rules = await session.run_sync(lambda conn: checks.rules(conn, workspace))
        rows = await repo.list_alerts(session, workspace, status, priority, rule_type)
        tz = await repo.workspace_timezone(session, workspace)
        counts = await repo.open_counts(session, workspace)
    now = datetime.now(UTC)
    items = []
    for r in rows:
        rule = rules.get(r["rule_type"])
        items.append(
            {
                **{k: r[k] for k in FIELDS},
                "category": rule["category"] if rule else "system",
                "label": rule["label"] if rule else r["rule_type"],
                "escalated": r["resolved_at"] is None
                and engine.escalated(
                    r["priority"], r["raised_at"], now, rule["escalate_after_hours"] if rule else 24
                ),
            }
        )
    by_category: dict = {}
    for rule_type_, prio, n in counts:
        cat = rules.get(rule_type_, {"category": "system"})["category"]
        by_category.setdefault(cat, {"major": 0, "minor": 0})[prio] += n
    return {"items": items, "open_by_category": by_category, "timezone": tz}


async def resolve(db, workspace, user_id, trace_id, alert_id, revision: int, comment) -> None:
    async with db.transaction(workspace) as session:
        row = await repo.lock(session, workspace, alert_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Alert was not found.")
        if row["revision"] != revision or row["resolved_at"] is not None:
            raise AppError(409, "REVISION_CONFLICT", "Alert changed. Refresh before trying again.")
        await repo.resolve(session, workspace, alert_id, user_id, comment)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="alerts.resolved",
            trace_id=trace_id,
            entity_type="alert",
            entity_id=str(alert_id),
            after={"comment": comment},
        )


async def resolve_all(db, workspace, user_id, trace_id, rule_type, comment) -> int:
    async with db.transaction(workspace) as session:
        n = await repo.resolve_all(session, workspace, user_id, comment, rule_type)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="alerts.resolved_all",
            trace_id=trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after={"count": n, "rule_type": rule_type},
        )
    return n
