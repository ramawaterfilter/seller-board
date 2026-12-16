"""cost.return_cost_profile and cost.return_surcharge rows (WP-35). Lock, update and soft
delete of profiles go through repo.common with TABLE / COLUMNS."""

from sqlalchemy import text

TABLE = "cost.return_cost_profile"
COLUMNS = (
    "id, store_id, name, currency, return_ship_per_item, proc_per_package, proc_per_item, "
    "starts_on, ends_on, revision, updated_at"
)


async def list_profiles(session, workspace):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {COLUMNS} FROM cost.return_cost_profile
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY starts_on DESC, name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def surcharges(session, workspace, ids: list):
    return (
        (
            await session.execute(
                text("""
        SELECT profile_id, country, amount, currency FROM cost.return_surcharge
        WHERE workspace_id = :ws AND profile_id = ANY(:ids) ORDER BY country"""),
                {"ws": workspace, "ids": ids},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, fields: list, params: dict):
    """fields: the profile columns supplied; params: ws, user and every field."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO cost.return_cost_profile (workspace_id, created_by, {", ".join(fields)})
            VALUES (:ws, :user, {", ".join(":" + f for f in fields)})
            RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def insert_surcharge(session, params: dict) -> None:
    """params: ws, profile, country, amount, currency."""
    await session.execute(
        text("""
                INSERT INTO cost.return_surcharge
                  (workspace_id, profile_id, country, amount, currency)
                VALUES (:ws, :profile, :country, :amount, :currency)"""),
        params,
    )
