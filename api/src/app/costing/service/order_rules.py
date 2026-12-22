"""Order inclusion rules and return cost profiles (WP-35, replica M5d). Writes are
revision-checked, soft-deleted and audited through service.records."""

from decimal import Decimal

from app.costing.repo import order_rules, return_costs
from app.costing.service import records
from app.errors import AppError
from app.platform.audit import append_audit

RULE_TYPES = ("status", "channel", "tag")
RETURN_MONEY = ("return_ship_per_item", "proc_per_package", "proc_per_item")


def check_inclusion(r: dict) -> None:
    if r["rule_type"] not in RULE_TYPES:
        raise AppError(400, "VALIDATION_ERROR", "Rule type must be status, channel or tag.")
    if r["treat_as_rto"] and not r["retain_costs"]:
        raise AppError(400, "VALIDATION_ERROR", "RTO orders always keep their costs (CALC-104).")


# ---- order inclusion rules -------------------------------------------------------------------
def ensure_status_rule(conn, workspace, user, value: str) -> None:
    """Sync: a workspace-wide status rule exists (no-op when present)."""
    order_rules.ensure_status_rule(conn, workspace, user, value)


async def list_inclusion_rules(db, workspace):
    """-> (rule rows, observed statuses / channels / tags of the last 365 days)."""
    async with db.transaction(workspace) as session:
        rows = await order_rules.list_rules(session, workspace)
        seen = await order_rules.observed(session, workspace)
    return rows, seen


async def create_inclusion_rule(db, workspace, actor, trace_id, data: dict):
    check_inclusion(data)
    async with db.transaction(workspace) as session:
        await records.owned(session, workspace, "ws.store", data["store_id"])
        if await order_rules.duplicate(session, {**data, "ws": workspace}):
            raise AppError(409, "RULE_EXISTS", "This rule already exists for that store.")
        row = await order_rules.insert(session, {**data, "ws": workspace, "user": actor})
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="order_inclusion_rule.created",
            trace_id=trace_id,
            entity_type="order_inclusion_rule",
            entity_id=str(row["id"]),
            after={k: None if v is None else str(v) for k, v in data.items()},
        )
    return row


async def update_inclusion_rule(db, workspace, actor, trace_id, rule_id, patch: dict):
    revision, changes = records.split_patch(patch)
    table, columns = order_rules.TABLE, order_rules.COLUMNS
    async with db.transaction(workspace) as session:
        row = await records.locked(session, workspace, table, columns, rule_id, revision)
        check_inclusion({**row, **changes})
        return await records.patch(
            session,
            trace_id,
            workspace,
            actor,
            table,
            columns,
            rule_id,
            changes,
            row,
            "order_inclusion_rule.updated",
        )


async def delete_inclusion_rule(db, workspace, actor, trace_id, rule_id, revision: int) -> None:
    await records.remove(
        db,
        workspace,
        actor,
        trace_id,
        order_rules.TABLE,
        order_rules.COLUMNS,
        rule_id,
        revision,
        "order_inclusion_rule.deleted",
    )


# ---- return cost profiles --------------------------------------------------------------------
async def _surcharges(session, workspace, ids) -> dict:
    out: dict = {}
    for r in await return_costs.surcharges(session, workspace, list(ids)):
        out.setdefault(r["profile_id"], []).append(dict(r))
    return out


async def list_return_profiles(db, workspace):
    """-> (profile rows, {profile id: surcharge rows})."""
    async with db.transaction(workspace) as session:
        rows = await return_costs.list_profiles(session, workspace)
        extra = await _surcharges(session, workspace, [r["id"] for r in rows])
    return rows, extra


async def create_return_profile(db, workspace, actor, trace_id, data: dict, surcharges: list):
    """-> (profile row, its surcharge rows). data excludes the surcharges."""
    records.check_dates(data)
    countries = [s["country"] for s in surcharges]
    if len(set(countries)) != len(countries):
        raise AppError(400, "VALIDATION_ERROR", "Each country may have one surcharge.")
    fields = [k for k in data if k != "surcharges"]
    async with db.transaction(workspace) as session:
        await records.owned(session, workspace, "ws.store", data["store_id"])
        row = await return_costs.insert(
            session,
            fields,
            {**records.decimals(data, RETURN_MONEY), "ws": workspace, "user": actor},
        )
        for s in surcharges:
            await return_costs.insert_surcharge(
                session,
                {
                    "ws": workspace,
                    "profile": row["id"],
                    "country": s["country"],
                    "amount": Decimal(s["amount"]),
                    "currency": data["currency"],
                },
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="return_cost_profile.created",
            trace_id=trace_id,
            entity_type="return_cost_profile",
            entity_id=str(row["id"]),
            after={
                **{k: None if v is None else str(v) for k, v in data.items()},
                "surcharges": {s["country"]: s["amount"] for s in surcharges},
            },
        )
        extra = await _surcharges(session, workspace, [row["id"]])
    return row, extra.get(row["id"], [])


async def update_return_profile(db, workspace, actor, trace_id, profile_id, patch: dict):
    """-> (updated profile row, its surcharge rows)."""
    revision, changes = records.split_patch(patch)
    table, columns = return_costs.TABLE, return_costs.COLUMNS
    async with db.transaction(workspace) as session:
        row = await records.locked(session, workspace, table, columns, profile_id, revision)
        records.check_dates({**row, **changes})
        updated = await records.patch(
            session,
            trace_id,
            workspace,
            actor,
            table,
            columns,
            profile_id,
            records.decimals(changes, RETURN_MONEY),
            row,
            "return_cost_profile.updated",
        )
        extra = await _surcharges(session, workspace, [profile_id])
    return updated, extra.get(profile_id, [])


async def delete_return_profile(db, workspace, actor, trace_id, profile_id, revision: int) -> None:
    await records.remove(
        db,
        workspace,
        actor,
        trace_id,
        return_costs.TABLE,
        return_costs.COLUMNS,
        profile_id,
        revision,
        "return_cost_profile.deleted",
    )
