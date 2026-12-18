"""cost.variant_merge rows (owner decision 2026-12-17; CALC-087 one COGS master): a duplicate
variant counted under its target from effective_from. Profit reads map through
cost.effective_variant() (migration 0034); these are the writes and the checks behind them."""

from sqlalchemy import text

COLUMNS = "id, from_variant_id, to_variant_id, effective_from, revision"


async def lock_workspace(session, workspace) -> None:
    """Serialise merges of one workspace so two requests cannot build a chain between them."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('cost.variant_merge:' || :ws))"),
        {"ws": str(workspace)},
    )


async def live_from(session, workspace, variant_id, lock: bool = False):
    """The live merge of the variant as a duplicate, or None."""
    return (
        (
            await session.execute(
                text(f"""SELECT {COLUMNS} FROM cost.variant_merge
                         WHERE workspace_id = :ws AND from_variant_id = :v AND deleted_at IS NULL
                         {"FOR UPDATE" if lock else ""}"""),
                {"ws": workspace, "v": variant_id},
            )
        )
        .mappings()
        .one_or_none()
    )


async def is_target(session, workspace, variant_id) -> bool:
    return (
        await session.execute(
            text("""SELECT EXISTS (SELECT 1 FROM cost.variant_merge WHERE workspace_id = :ws
                    AND to_variant_id = :v AND deleted_at IS NULL)"""),
            {"ws": workspace, "v": variant_id},
        )
    ).scalar_one()


async def sold_stores(session, workspace, variant_id) -> list:
    """Stores with an order line, a restatement or a posted B2B line of the variant (profit
    maps all three through cost.effective_variant, so all three bound effective_from)."""
    return list(
        (
            await session.execute(
                text("""SELECT h.store_id FROM ledger.order_line l
                        JOIN ledger.order_header h ON h.id = l.order_id
                        WHERE h.workspace_id = :ws AND l.variant_id = :v
                        UNION SELECT d.store_id FROM ledger.order_restatement d
                        WHERE d.workspace_id = :ws AND d.variant_id = :v
                        UNION SELECT f.store_id FROM b2b.v_posted_sales_fact f
                        WHERE f.workspace_id = :ws AND f.variant_id = :v"""),
                {"ws": workspace, "v": variant_id},
            )
        ).scalars()
    )


async def insert(session, params: dict):
    return (
        (
            await session.execute(
                text(f"""INSERT INTO cost.variant_merge (workspace_id, from_variant_id,
                           to_variant_id, effective_from, created_by)
                         VALUES (:ws, :src, :dst, :since, :by) RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


def merged_variant_ids(conn, workspace) -> set:
    """Duplicates with a live merge (sync connection for run_sync)."""
    return set(
        conn.execute(
            text("""SELECT from_variant_id FROM cost.variant_merge
                    WHERE workspace_id = :ws AND deleted_at IS NULL"""),
            {"ws": workspace},
        ).scalars()
    )
