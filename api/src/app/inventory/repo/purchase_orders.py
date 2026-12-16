"""inv.purchase_order / purchase_order_line rows (SCR-061, SCR-063) and the 'received' stock
movements they write (CALC-040)."""

from sqlalchemy import text

ORDER = (
    "o.id, o.number, o.supplier_id, s.name AS supplier, o.warehouse_id, w.code AS warehouse, "
    "o.status, o.currency, o.freight, o.ordered_on, o.expected_on, o.shipped_on, o.closed_on, "
    "o.notes, o.revision"
)


async def header(session, workspace, order_id):
    return (
        (
            await session.execute(
                text(f"""
        SELECT {ORDER} FROM inv.purchase_order o JOIN inv.supplier s ON s.id = o.supplier_id
        JOIN inv.warehouse w ON w.id = o.warehouse_id
        WHERE o.id = :id AND o.workspace_id = :ws"""),
                {"id": order_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def lines(session, workspace, order_id):
    return (
        (
            await session.execute(
                text("""
        SELECT l.id, l.variant_id, v.variant_sku AS sku, p.title, l.qty, l.unit_price,
               l.shipped_qty, l.received_qty, l.cost_batch_id
        FROM inv.purchase_order_line l JOIN cost.product_variant v ON v.id = l.variant_id
        JOIN cost.product p ON p.id = v.product_id
        WHERE l.purchase_order_id = :id AND l.workspace_id = :ws ORDER BY v.variant_sku"""),
                {"id": order_id, "ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def ids(session, workspace, where: str, params: dict):
    return (
        (
            await session.execute(
                text(f"SELECT id FROM inv.purchase_order WHERE workspace_id = :ws {where}"),
                {"ws": workspace, **params},
            )
        )
        .scalars()
        .all()
    )


async def workspace_timezone(session, workspace) -> str:
    return (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()


async def count_known(session, workspace, supplier_id, warehouse_id, variants: list) -> int:
    """Supplier + warehouse + products found in this workspace (2 + len(variants) when all)."""
    return (
        await session.execute(
            text("""
            SELECT (SELECT count(*) FROM inv.supplier WHERE id = :s AND workspace_id = :ws
                      AND deleted_at IS NULL)
                 + (SELECT count(*) FROM inv.warehouse WHERE id = :w AND workspace_id = :ws)
                 + (SELECT count(*) FROM cost.product_variant WHERE workspace_id = :ws
                      AND id = ANY(:vs))"""),
            {"s": supplier_id, "w": warehouse_id, "ws": workspace, "vs": variants},
        )
    ).scalar_one()


async def next_sequence(session, workspace) -> int:
    return (
        await session.execute(
            text("SELECT count(*) + 1 FROM inv.purchase_order WHERE workspace_id = :ws"),
            {"ws": workspace},
        )
    ).scalar_one()


async def number_taken(session, workspace, number: str) -> bool:
    return (
        await session.execute(
            text("""SELECT EXISTS (SELECT 1 FROM inv.purchase_order
                        WHERE workspace_id = :ws AND number = :n)"""),
            {"ws": workspace, "n": number},
        )
    ).scalar_one()


async def insert(session, params: dict):
    """params: ws, n, s, w, c, f, e, notes, user; returns the new id."""
    return (
        await session.execute(
            text("""
            INSERT INTO inv.purchase_order (workspace_id, number, supplier_id, warehouse_id,
              currency, freight, expected_on, notes, created_by)
            VALUES (:ws, :n, :s, :w, :c, :f, :e, :notes, :user) RETURNING id"""),
            params,
        )
    ).scalar_one()


async def insert_line(session, params: dict) -> None:
    """params: ws, po, v, q, p."""
    await session.execute(
        text("""
                INSERT INTO inv.purchase_order_line (workspace_id, purchase_order_id, variant_id,
                  qty, unit_price) VALUES (:ws, :po, :v, :q, :p)"""),
        params,
    )


async def lock(session, workspace, order_id):
    return (
        (
            await session.execute(
                text("""
        SELECT id, status, revision, currency, freight, number, warehouse_id
        FROM inv.purchase_order WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                {"id": order_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, workspace, order_id, changes: dict, status, today) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in changes)
    stamp = {"ordered": ", ordered_on = :today", "shipped": ", shipped_on = :today"}
    await session.execute(
        text(f"""
            UPDATE inv.purchase_order SET {sets}{stamp.get(status, "")}, revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
        {**changes, "id": order_id, "ws": workspace, "today": today},
    )


async def ship_all_lines(session, workspace, order_id) -> None:
    await session.execute(
        text("""UPDATE inv.purchase_order_line SET shipped_qty = qty
                        WHERE purchase_order_id = :id AND workspace_id = :ws"""),
        {"id": order_id, "ws": workspace},
    )


async def add_received(session, workspace, line_id, qty: int) -> None:
    await session.execute(
        text("""UPDATE inv.purchase_order_line SET received_qty = received_qty + :q
                        WHERE id = :id AND workspace_id = :ws"""),
        {"q": qty, "id": line_id, "ws": workspace},
    )


async def insert_received_movement(session, params: dict) -> None:
    """params: ws, wh, today, v, q, ref, line, user."""
    await session.execute(
        text("""
                INSERT INTO inv.stock_movement (workspace_id, warehouse_id, variant_id, day, kind,
                  qty, reference, po_line_id, created_by)
                VALUES (:ws, :wh, :v, :today, 'received', :q, :ref, :line, :user)"""),
        params,
    )


async def fully_received(session, workspace, order_id):
    return (
        await session.execute(
            text("""SELECT bool_and(received_qty >= shipped_qty) FROM inv.purchase_order_line
                        WHERE purchase_order_id = :id AND workspace_id = :ws"""),
            {"id": order_id, "ws": workspace},
        )
    ).scalar_one()


async def set_status(session, workspace, order_id, status: str) -> None:
    await session.execute(
        text("""UPDATE inv.purchase_order SET status = :s, revision = revision + 1,
                    updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
        {"s": status, "id": order_id, "ws": workspace},
    )


async def set_line_batch(session, workspace, line_id, batch_id) -> None:
    await session.execute(
        text("""UPDATE inv.purchase_order_line SET cost_batch_id = :b
                        WHERE id = :id AND workspace_id = :ws"""),
        {"b": batch_id, "id": line_id, "ws": workspace},
    )


async def close(session, workspace, order_id, today) -> None:
    await session.execute(
        text("""UPDATE inv.purchase_order SET status = 'closed', closed_on = :today,
                    revision = revision + 1, updated_at = now()
                    WHERE id = :id AND workspace_id = :ws"""),
        {"id": order_id, "ws": workspace, "today": today},
    )
