"""SQL of the synthetic inventory seed (replica M6b, `service/demo.py`). Every insert is
idempotent (fixed ids, ON CONFLICT DO NOTHING)."""

from sqlalchemy import text


def set_workspace(conn, workspace) -> None:
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})


def stores(conn, workspace):
    return conn.execute(
        text("SELECT id, market FROM ws.store WHERE workspace_id = :ws"), {"ws": workspace}
    ).all()


def variants(conn, workspace):
    return conn.execute(
        text("SELECT id, variant_sku FROM cost.product_variant WHERE workspace_id = :ws"),
        {"ws": workspace},
    ).all()


def insert_warehouse(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.warehouse (id, workspace_id, code, name, kind)
                    VALUES (:id, :ws, :code, :name, :kind) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_fulfilment_source(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.fulfilment_source (store_id, workspace_id, warehouse_id)
                    VALUES (:s, :ws, :wh) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_location_map(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.location_map (id, workspace_id, source, location, warehouse_id)
                    VALUES (:id, :ws, :src, :loc, :wh) ON CONFLICT DO NOTHING"""),
        params,
    )


def units_sold_by_store(conn, workspace):
    """(store_id, variant_id, store-local day, units) over the whole ledger."""
    return conn.execute(
        text("""SELECT h.store_id, l.variant_id, ((h.order_ts) AT TIME ZONE s.timezone)::date,
                       sum(l.qty_ordered)
                FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
                JOIN ws.store s ON s.id = h.store_id
                WHERE h.workspace_id = :ws AND l.variant_id IS NOT NULL
                GROUP BY 1, 2, 3"""),
        {"ws": workspace},
    )


def insert_snapshots(conn, rows: list[dict]) -> None:
    conn.execute(
        text("""INSERT INTO inv.stock_snapshot (workspace_id, warehouse_id, variant_id, day,
                      available, reserved, damaged, source)
                    VALUES (:ws, :wh, :v, :day, :available, :reserved, :damaged, 'synthetic')
                    ON CONFLICT DO NOTHING"""),
        rows,
    )


def insert_movements(conn, rows: list[dict]) -> None:
    conn.execute(
        text("""INSERT INTO inv.stock_movement (id, workspace_id, warehouse_id, variant_id,
                      day, kind, qty, reference)
                    VALUES (:id, :ws, :wh, :v, :day, :kind, :qty, :ref) ON CONFLICT DO NOTHING"""),
        rows,
    )


def insert_supplier(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.supplier (id, workspace_id, name, currency, mfg_days, ship_days,
                      payment_terms)
                    VALUES (:id, :ws, :name, 'INR', :mfg, :ship, '30 days net')
                    ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_product_setting(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.product_setting (workspace_id, variant_id, supplier_id,
                      mfg_days,
                      ship_days, buffer_days, target_days, moq, carton)
                    VALUES (:ws, :v, :s, 20, 7, 5, 60, 48, 24) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_purchase_order(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.purchase_order (id, workspace_id, number, supplier_id,
                      warehouse_id, status, currency, freight, ordered_on, expected_on, shipped_on)
                    VALUES (:id, :ws, :n, :s, :wh, :status, 'INR', 2400, :ordered, :expected,
                      CASE WHEN :status = 'shipped' THEN CAST(:ordered AS date) + 20 END)
                    ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_purchase_order_line(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.purchase_order_line (id, workspace_id,
                              purchase_order_id,
                              variant_id, qty, unit_price, shipped_qty, received_qty)
                            VALUES (:id, :ws, :po, :v, :q, :p, :sh, :rc) ON CONFLICT DO NOTHING"""),
        params,
    )
