"""cust.replenishment_cycle rows (SCR-132, CALC-106): revisioned, soft-deleted."""

from uuid import UUID

from sqlalchemy import text

COLUMNS = "id, variant_id, cycle_days, grace_days, revision"


def list_cycles(conn, workspace: UUID) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
        SELECT c.id, c.variant_id, c.cycle_days, c.grace_days, c.revision, v.variant_sku AS sku,
               p.title
        FROM cust.replenishment_cycle c
        JOIN cost.product_variant v ON v.id = c.variant_id
        JOIN cost.product p ON p.id = v.product_id
        WHERE c.workspace_id = :ws AND c.deleted_at IS NULL ORDER BY p.title, v.variant_sku"""),
            {"ws": workspace},
        ).mappings()
    ]


async def variant_exists(session, workspace, variant_id) -> bool:
    return (
        await session.execute(
            text("""
            SELECT EXISTS (SELECT 1 FROM cost.product_variant
                           WHERE id = :v AND workspace_id = :ws)"""),
            {"v": variant_id, "ws": workspace},
        )
    ).scalar_one()


async def cycle_exists(session, workspace, variant_id) -> bool:
    return (
        await session.execute(
            text("""
            SELECT EXISTS (SELECT 1 FROM cust.replenishment_cycle
              WHERE workspace_id = :ws AND variant_id = :v AND deleted_at IS NULL)"""),
            {"v": variant_id, "ws": workspace},
        )
    ).scalar_one()


async def insert(session, params: dict):
    """params: ws, v, cycle, grace, user."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO cust.replenishment_cycle (workspace_id, variant_id, cycle_days, grace_days,
              created_by)
            VALUES (:ws, :v, :cycle, :grace, :user) RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def lock(session, workspace, cycle_id):
    return (
        (
            await session.execute(
                text(f"""
        SELECT {COLUMNS} FROM cust.replenishment_cycle
        WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"""),
                {"id": cycle_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, workspace, cycle_id, changes: dict):
    sets = ", ".join(f"{k} = :{k}" for k in changes)
    return (
        (
            await session.execute(
                text(f"""
            UPDATE cust.replenishment_cycle SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {COLUMNS}"""),
                {**changes, "id": cycle_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )


async def soft_delete(session, workspace, cycle_id) -> None:
    await session.execute(
        text("""
            UPDATE cust.replenishment_cycle SET deleted_at = now(), revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
        {"id": cycle_id, "ws": workspace},
    )
