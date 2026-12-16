"""Generic SQL for the costing context's revisioned, soft-deleted rows (fulfilment profiles,
payment-fee rules, order inclusion rules, return cost profiles) and ownership probes.
`table` and `columns` are module constants from the calling repo, never user input."""

from sqlalchemy import text


async def exists(session, table: str, workspace, row_id) -> bool:
    return (
        await session.execute(
            text(f"SELECT EXISTS (SELECT 1 FROM {table} WHERE id=:id AND workspace_id=:ws)"),
            {"id": row_id, "ws": workspace},
        )
    ).scalar_one()


async def lock(session, table: str, columns: str, workspace, row_id):
    return (
        (
            await session.execute(
                text(f"""
        SELECT {columns} FROM {table} WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL
        FOR UPDATE"""),
                {"id": row_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, table: str, columns: str, workspace, row_id, changes: dict):
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    return (
        (
            await session.execute(
                text(f"""
        UPDATE {table} SET {assignments}, revision = revision + 1, updated_at = now()
        WHERE id = :id AND workspace_id = :ws RETURNING {columns}"""),
                {**changes, "id": row_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )


async def soft_delete(session, table: str, workspace, row_id) -> None:
    await session.execute(
        text(f"""
        UPDATE {table} SET deleted_at = now(), revision = revision + 1, updated_at = now()
        WHERE id = :id AND workspace_id = :ws"""),
        {"id": row_id, "ws": workspace},
    )
