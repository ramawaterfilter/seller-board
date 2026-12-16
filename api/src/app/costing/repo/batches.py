# ruff: noqa: E501
"""cost.cost_batch and its landed-cost cost.batch_element rows (SCR-021, SCR-022; CALC-008,
CALC-086). Async functions take an AsyncSession, sync ones a run_sync connection."""

from sqlalchemy import text

BATCH_COLUMNS = (
    "id, variant_id, store_id, method, receipt_date, unit_cost, currency, comment, "
    "source, revision, updated_at"
)


async def for_variant(session, workspace, variant_id):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {BATCH_COLUMNS} FROM cost.cost_batch
            WHERE variant_id = :id AND workspace_id = :ws AND deleted_at IS NULL
            ORDER BY receipt_date DESC, store_id NULLS FIRST"""),
                {"id": variant_id, "ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def exists_on(session, workspace, variant_id, store_id, receipt_date, exclude) -> bool:
    return (
        await session.execute(
            text("""
        SELECT EXISTS (SELECT 1 FROM cost.cost_batch WHERE workspace_id = :ws AND variant_id = :v
          AND store_id IS NOT DISTINCT FROM :store AND receipt_date = :day AND deleted_at IS NULL
          AND (CAST(:exclude AS uuid) IS NULL OR id <> CAST(:exclude AS uuid)))"""),
            {
                "ws": workspace,
                "v": variant_id,
                "store": store_id,
                "day": receipt_date,
                "exclude": exclude,
            },
        )
    ).scalar_one()


async def insert_manual(session, params: dict):
    """params: ws, v, store, method, day, cost, currency, comment."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO cost.cost_batch(workspace_id, variant_id, store_id, method, receipt_date,
              unit_cost, currency, comment, source)
            VALUES (:ws, :v, :store, :method, :day, :cost, :currency, :comment, 'manual')
            RETURNING {BATCH_COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def lock(session, workspace, batch_id):
    return (
        (
            await session.execute(
                text(f"""
        SELECT {BATCH_COLUMNS} FROM cost.cost_batch
        WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"""),
                {"id": batch_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, workspace, batch_id, changes: dict):
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    return (
        (
            await session.execute(
                text(f"""
            UPDATE cost.cost_batch SET {assignments}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {BATCH_COLUMNS}"""),
                {**changes, "id": batch_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )


async def soft_delete(session, workspace, batch_id) -> None:
    await session.execute(
        text("""
            UPDATE cost.cost_batch SET deleted_at = now(), revision = revision + 1,
              updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
        {"id": batch_id, "ws": workspace},
    )


async def insert_po_batch(session, params: dict):
    """params: ws, v, day, units, cost, currency, po, comment (F-C11, CALC-086)."""
    return (
        await session.execute(
            text("""
        INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date,
          units_received, unit_cost, currency, source, purchase_order_id, comment)
        VALUES (:ws, :v, 'period', :day, :units, :cost, :currency, 'purchase_order', :po, :comment)
        RETURNING id"""),
            params,
        )
    ).scalar_one()


# ---- landed cost (sync) ---------------------------------------------------------------------
def landed(conn, workspace):
    return (
        conn.execute(
            text("""
        SELECT b.id, b.variant_id, v.variant_sku AS sku, p.title, b.receipt_date, b.unit_cost, b.currency,
               b.units_received, b.landed, b.duty_policy, b.cost_status, b.revision, b.source
        FROM cost.cost_batch b JOIN cost.product_variant v ON v.id = b.variant_id JOIN cost.product p ON p.id = v.product_id
        WHERE b.workspace_id = :ws AND b.deleted_at IS NULL AND b.source <> 'bundle'
        ORDER BY b.receipt_date DESC, v.variant_sku LIMIT 300"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )


def elements(conn, workspace):
    return conn.execute(
        text("""SELECT id, batch_id, element, amount, currency, element_date, final, note FROM cost.batch_element
                WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY element_date, element"""),
        {"ws": workspace},
    ).mappings()


def lock_any(conn, workspace, batch_id):
    return (
        conn.execute(
            text(
                "SELECT * FROM cost.cost_batch WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"
            ),
            {"id": batch_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def retire_elements(conn, batch_id) -> None:
    conn.execute(
        text(
            "UPDATE cost.batch_element SET deleted_at = now(), revision = revision + 1 WHERE batch_id = :b AND deleted_at IS NULL"
        ),
        {"b": batch_id},
    )


def insert_element(conn, params: dict) -> None:
    """params: ws, b, el, amt, cur, d, f, n, u."""
    conn.execute(
        text("""INSERT INTO cost.batch_element (workspace_id, batch_id, element, amount, currency, element_date, final, note, created_by)
                    VALUES (:ws, :b, :el, :amt, :cur, :d, :f, :n, :u)"""),
        params,
    )


def set_landed(conn, params: dict) -> None:
    """params: c, u, d, s, id."""
    conn.execute(
        text("""UPDATE cost.cost_batch SET unit_cost = :c, units_received = :u, landed = true, duty_policy = :d,
                cost_status = :s, updated_at = now(), revision = revision + 1 WHERE id = :id"""),
        params,
    )
