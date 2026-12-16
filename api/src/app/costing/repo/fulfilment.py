"""cost.fulfilment_profile rows: shipping and pick & pack profiles (WP-13 / WP-35).
Lock, update and soft delete go through repo.common with TABLE / COLUMNS."""

from sqlalchemy import text

TABLE = "cost.fulfilment_profile"
COLUMNS = (
    "id, store_id, variant_id, kind, name, currency, cost_per_unit, per_order, per_item, "
    "first_x, first_x_rate, starts_on, ends_on, revision, updated_at"
)
FIELDS = (
    "store_id",
    "variant_id",
    "name",
    "currency",
    "cost_per_unit",
    "per_order",
    "per_item",
    "first_x",
    "first_x_rate",
    "starts_on",
    "ends_on",
)


async def list_profiles(session, workspace):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {COLUMNS} FROM cost.fulfilment_profile
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY kind, starts_on DESC, name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, params: dict):
    """params: ws, kind, user and every FIELDS key."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO cost.fulfilment_profile
              (workspace_id, kind, created_by, {", ".join(FIELDS)})
            VALUES (:ws, :kind, :user, {", ".join(":" + f for f in FIELDS)})
            RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )
