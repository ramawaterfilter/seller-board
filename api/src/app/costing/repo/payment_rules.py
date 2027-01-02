"""cost.payment_fee_rule rows (WP-13 / WP-35). Lock, update and soft delete go through
repo.common with TABLE / COLUMNS."""

from sqlalchemy import text

TABLE = "cost.payment_fee_rule"
COLUMNS = (
    "id, store_id, payment_method, gateway, name, mode, platform_pct, gateway_pct, fixed_fee, "
    "currency, starts_on, ends_on, revision, updated_at"
)
FIELDS = (
    "store_id",
    "payment_method",
    "gateway",
    "name",
    "mode",
    "platform_pct",
    "gateway_pct",
    "fixed_fee",
    "currency",
    "starts_on",
    "ends_on",
)


async def list_rules(session, workspace):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {COLUMNS} FROM cost.payment_fee_rule
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY starts_on DESC, name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, params: dict):
    """params: ws, user and every FIELDS key."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO cost.payment_fee_rule(workspace_id, created_by, {", ".join(FIELDS)})
            VALUES (:ws, :user, {", ".join(":" + f for f in FIELDS)})
            RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )
