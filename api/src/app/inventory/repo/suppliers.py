"""inv.supplier rows (SCR-062): revisioned, soft-deleted."""

from sqlalchemy import text

SUPPLIER = "id, name, currency, mfg_days, ship_days, payment_terms, notes, revision"


async def list_suppliers(session, workspace):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {SUPPLIER},
              (SELECT count(*) FROM inv.purchase_order o WHERE o.supplier_id = s.id
                 AND o.status IN ('ordered', 'shipped', 'received')) AS open_orders
            FROM inv.supplier s WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, params: dict):
    """params: ws, user, name, currency, mfg_days, ship_days, payment_terms, notes."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO inv.supplier (workspace_id, created_by, name, currency, mfg_days,
              ship_days, payment_terms, notes)
            VALUES (:ws, :user, :name, :currency, :mfg_days, :ship_days, :payment_terms, :notes)
            RETURNING {SUPPLIER}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def lock(session, workspace, supplier_id):
    return (
        (
            await session.execute(
                text(f"""SELECT {SUPPLIER} FROM inv.supplier
                         WHERE id = :id AND workspace_id = :ws
                         AND deleted_at IS NULL FOR UPDATE"""),
                {"id": supplier_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, workspace, supplier_id, changes: dict):
    sets = ", ".join(f"{k} = :{k}" for k in changes)
    return (
        (
            await session.execute(
                text(f"""
            UPDATE inv.supplier SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {SUPPLIER}"""),
                {**changes, "id": supplier_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )
