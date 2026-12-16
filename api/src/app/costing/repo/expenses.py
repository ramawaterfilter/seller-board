"""cost.expense rows (WP-10, SCR-030 indirect / SCR-031 variable; F-D07, F-D08)."""

from sqlalchemy import text

COLUMNS = (
    "id, store_id, kind, name, category, amount, currency, frequency, calc_basis, "
    "rate, show_under_advertising, starts_on, ends_on, revision, updated_at"
)
FIELDS = (
    "store_id",
    "name",
    "category",
    "amount",
    "currency",
    "frequency",
    "calc_basis",
    "rate",
    "show_under_advertising",
    "starts_on",
    "ends_on",
)


async def list_expenses(session, workspace, kind):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {COLUMNS} FROM cost.expense
            WHERE workspace_id = :ws AND deleted_at IS NULL
              AND (CAST(:kind AS text) IS NULL OR kind = CAST(:kind AS text))
            ORDER BY kind, starts_on DESC, name"""),
                {"ws": workspace, "kind": kind},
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
            INSERT INTO cost.expense(workspace_id, kind, created_by, {", ".join(FIELDS)})
            VALUES (:ws, :kind, :user, {", ".join(":" + f for f in FIELDS)})
            RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def lock(session, workspace, expense_id):
    return (
        (
            await session.execute(
                text(f"""
        SELECT {COLUMNS} FROM cost.expense
        WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"""),
                {"id": expense_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, workspace, expense_id, values: dict):
    assignments = ", ".join(f"{col}=:{col}" for col in values)
    return (
        (
            await session.execute(
                text(f"""
            UPDATE cost.expense SET {assignments}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {COLUMNS}"""),
                {**values, "id": expense_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )


async def soft_delete(session, workspace, expense_id) -> None:
    await session.execute(
        text("""
            UPDATE cost.expense SET deleted_at = now(), revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
        {"id": expense_id, "ws": workspace},
    )
