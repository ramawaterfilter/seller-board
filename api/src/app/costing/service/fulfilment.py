"""Fulfilment profiles (shipping, pick & pack) and payment-fee rules (WP-13 / WP-35).
Writes are revision-checked, soft-deleted and audited through service.records."""

from app.costing.repo import fulfilment, payment_rules, stores
from app.costing.service import records
from app.errors import AppError
from app.platform.audit import append_audit

PROFILE_MONEY = ("cost_per_unit", "per_order", "per_item", "first_x_rate")
RULE_DECIMALS = ("platform_pct", "gateway_pct", "fixed_fee")


def check_profile(p: dict) -> None:
    def bad(message):
        raise AppError(400, "VALIDATION_ERROR", message)

    if p["kind"] not in ("shipping", "pick_pack"):
        bad("Kind must be shipping or pick_pack.")
    if p.get("ends_on") and p["ends_on"] < p["starts_on"]:
        bad("End date is before the start date.")
    if p["kind"] == "shipping":
        if p.get("cost_per_unit") is None or any(
            p.get(k) is not None for k in ("per_order", "per_item", "first_x", "first_x_rate")
        ):
            bad("Shipping profiles need a cost per unit only.")
    else:
        if (
            p.get("per_order") is None
            or p.get("per_item") is None
            or p.get("cost_per_unit") is not None
        ):
            bad("Pick & pack profiles need per-order and per-item costs.")
        if p.get("variant_id") is not None:
            bad("Pick & pack profiles apply to whole orders, not one product.")
        if (p.get("first_x") is None) != (p.get("first_x_rate") is None):
            bad("First-X items and their rate go together.")


def check_rule(r: dict) -> None:
    if r["payment_method"] not in ("any", "prepaid", "cod") or r["mode"] not in ("rule", "auto"):
        raise AppError(400, "VALIDATION_ERROR", "Unknown payment method or mode.")
    if r.get("gateway") is not None and not (
        isinstance(r["gateway"], str) and r["gateway"] == r["gateway"].strip().lower()
    ):
        raise AppError(400, "VALIDATION_ERROR", "Gateway is a lower-case code (e.g. paypal).")
    records.check_dates(r)


async def _create(db, workspace, actor, trace_id, data, insert, params, entity_type):
    """Audited insert of one row; `params` already holds ws and user."""
    async with db.transaction(workspace) as session:
        await records.owned(session, workspace, "ws.store", data["store_id"])
        if "variant_id" in data:
            await records.owned(session, workspace, "cost.product_variant", data["variant_id"])
        row = await insert(session, params)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action=f"{entity_type}.created",
            trace_id=trace_id,
            entity_type=entity_type,
            entity_id=str(row["id"]),
            after={k: None if v is None else str(v) for k, v in data.items()},
        )
    return row


async def _update(db, workspace, actor, trace_id, repo, row_id, patch, check, money_keys, action):
    revision, changes = records.split_patch(patch)
    async with db.transaction(workspace) as session:
        row = await records.locked(session, workspace, repo.TABLE, repo.COLUMNS, row_id, revision)
        check({**row, **changes})
        return await records.patch(
            session,
            trace_id,
            workspace,
            actor,
            repo.TABLE,
            repo.COLUMNS,
            row_id,
            records.decimals(changes, money_keys),
            row,
            action,
        )


# ---- fulfilment profiles ---------------------------------------------------------------------
async def list_profiles(db, workspace):
    """-> (profile rows, active stores with their shipping policy)."""
    async with db.transaction(workspace) as session:
        rows = await fulfilment.list_profiles(session, workspace)
        policies = await stores.active_policies(session, workspace)
    return rows, policies


async def create_profile(db, workspace, actor, trace_id, data: dict):
    check_profile(data)
    params = {**records.decimals(data, PROFILE_MONEY), "ws": workspace, "user": actor}
    return await _create(
        db, workspace, actor, trace_id, data, fulfilment.insert, params, "fulfilment_profile"
    )


async def update_profile(db, workspace, actor, trace_id, profile_id, patch: dict):
    return await _update(
        db,
        workspace,
        actor,
        trace_id,
        fulfilment,
        profile_id,
        patch,
        check_profile,
        PROFILE_MONEY,
        "fulfilment_profile.updated",
    )


async def delete_profile(db, workspace, actor, trace_id, profile_id, revision: int) -> None:
    await records.remove(
        db,
        workspace,
        actor,
        trace_id,
        fulfilment.TABLE,
        fulfilment.COLUMNS,
        profile_id,
        revision,
        "fulfilment_profile.deleted",
    )


# ---- payment-fee rules -----------------------------------------------------------------------
async def list_rules(db, workspace):
    async with db.transaction(workspace) as session:
        return await payment_rules.list_rules(session, workspace)


async def create_rule(db, workspace, actor, trace_id, data: dict):
    check_rule(data)
    params = {**records.decimals(data, RULE_DECIMALS), "ws": workspace, "user": actor}
    return await _create(
        db, workspace, actor, trace_id, data, payment_rules.insert, params, "payment_fee_rule"
    )


async def update_rule(db, workspace, actor, trace_id, rule_id, patch: dict):
    return await _update(
        db,
        workspace,
        actor,
        trace_id,
        payment_rules,
        rule_id,
        patch,
        check_rule,
        RULE_DECIMALS,
        "payment_fee_rule.updated",
    )


async def delete_rule(db, workspace, actor, trace_id, rule_id, revision: int) -> None:
    await records.remove(
        db,
        workspace,
        actor,
        trace_id,
        payment_rules.TABLE,
        payment_rules.COLUMNS,
        rule_id,
        revision,
        "payment_fee_rule.deleted",
    )
