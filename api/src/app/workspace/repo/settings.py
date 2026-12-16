"""ws.workspace settings row (REQ-008 retention, reporting currency, timezone, periods)."""

from sqlalchemy import text

SETTINGS_COLUMNS = (
    "id,name,reporting_currency,fx_policy,timezone,period_start_day,"
    "fiscal_year_start_month,retention_months,demo_mode,revision"
)


async def get(session, workspace):
    return (
        (
            await session.execute(
                text(f"SELECT {SETTINGS_COLUMNS} FROM ws.workspace WHERE id=:id"),
                {"id": workspace},
            )
        )
        .mappings()
        .one()
    )


async def for_update(session, workspace):
    return (
        (
            await session.execute(
                text("SELECT * FROM ws.workspace WHERE id=:id FOR UPDATE"),
                {"id": workspace},
            )
        )
        .mappings()
        .one()
    )


async def update(session, changes: dict, workspace) -> None:
    """changes keys come from a fixed column allow-list (service WORKSPACE_FIELDS)."""
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    await session.execute(
        text(
            f"UPDATE ws.workspace SET {assignments}, revision=revision+1, "
            "updated_at=now() WHERE id=:id"
        ),
        {**changes, "id": workspace},
    )
