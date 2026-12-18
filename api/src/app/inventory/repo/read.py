"""Read model for inventory planning (WP-15). Stock snapshots and movements in units;
sales units come from the ledger through each store's fulfilment warehouse."""

from datetime import date
from uuid import UUID

from sqlalchemy import text

LOCAL_DAY = "((h.order_ts) AT TIME ZONE s.timezone)::date"


def _all(conn, sql: str, **params) -> list[dict]:
    return [dict(r) for r in conn.execute(text(sql), params).mappings()]


def warehouses(conn, workspace: UUID) -> list[dict]:
    return _all(
        conn,
        """SELECT w.id, w.code, w.name, w.kind,
                  coalesce(array_agg(f.store_id) FILTER (WHERE f.store_id IS NOT NULL), '{}')
                    AS stores,
                  coalesce((SELECT array_agg(m.source || ': ' || m.location ORDER BY m.location)
                            FROM inv.location_map m WHERE m.warehouse_id = w.id), '{}') AS locations
           FROM inv.warehouse w LEFT JOIN inv.fulfilment_source f ON f.warehouse_id = w.id
           WHERE w.workspace_id = :ws GROUP BY w.id ORDER BY w.code""",
        ws=workspace,
    )


def latest_stock(conn, workspace: UUID, warehouse_ids: list, as_of: date) -> list[dict]:
    return _all(
        conn,
        """SELECT DISTINCT ON (x.warehouse_id, x.variant_id) x.warehouse_id, x.variant_id, x.day,
                  x.available, x.reserved, x.damaged, x.prep, v.variant_sku AS sku, p.title
           FROM inv.stock_snapshot x JOIN cost.product_variant v ON v.id = x.variant_id
           JOIN cost.product p ON p.id = v.product_id
           WHERE x.workspace_id = :ws AND x.warehouse_id = ANY(:whs) AND x.day <= :d
           ORDER BY x.warehouse_id, x.variant_id, x.day DESC""",
        ws=workspace,
        whs=warehouse_ids,
        d=as_of,
    )


def oos_days(conn, workspace: UUID, warehouse_ids: list, since: date, until: date) -> list[dict]:
    return _all(
        conn,
        """SELECT warehouse_id, variant_id, day FROM inv.stock_snapshot
           WHERE workspace_id = :ws AND warehouse_id = ANY(:whs) AND available = 0
             AND day BETWEEN :a AND :b""",
        ws=workspace,
        whs=warehouse_ids,
        a=since,
        b=until,
    )


def units_sold(conn, workspace: UUID, warehouse_ids: list, since: date, until: date) -> list[dict]:
    """Physical units shipped: every order line of stores fulfilled by the warehouse. A merged
    duplicate's units count under its target (cost.effective_variant, owner decision 2026-12-17)."""
    return _all(
        conn,
        f"""SELECT f.warehouse_id, CASE WHEN EXISTS (SELECT 1 FROM cost.variant_merge m0
                      WHERE m0.deleted_at IS NULL)
                    THEN cost.effective_variant(h.workspace_id, l.variant_id, {LOCAL_DAY})
                    ELSE l.variant_id END AS variant_id,
                  {LOCAL_DAY} AS day, sum(l.qty_ordered) AS units
            FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
            JOIN ws.store s ON s.id = h.store_id
            JOIN inv.fulfilment_source f ON f.store_id = h.store_id
            WHERE h.workspace_id = :ws AND f.warehouse_id = ANY(:whs) AND l.variant_id IS NOT NULL
              AND {LOCAL_DAY} BETWEEN :a AND :b
            GROUP BY 1, 2, 3""",
        ws=workspace,
        whs=warehouse_ids,
        a=since,
        b=until,
    )


def pipeline(conn, workspace: UUID, warehouse_ids: list) -> list[dict]:
    """Ordered (not yet shipped) and incoming (shipped, not yet received) units per product;
    each PO line is counted once (CALC-039)."""
    return _all(
        conn,
        """SELECT o.warehouse_id, l.variant_id,
                  sum(CASE WHEN o.status = 'ordered' THEN l.qty ELSE 0 END) AS ordered,
                  sum(CASE WHEN o.status IN ('shipped', 'received')
                           THEN greatest(l.shipped_qty - l.received_qty, 0) ELSE 0 END) AS incoming
           FROM inv.purchase_order o JOIN inv.purchase_order_line l ON l.purchase_order_id = o.id
           WHERE o.workspace_id = :ws AND o.warehouse_id = ANY(:whs)
             AND o.status IN ('ordered', 'shipped', 'received')
           GROUP BY 1, 2""",
        ws=workspace,
        whs=warehouse_ids,
    )


def settings(conn, workspace: UUID) -> dict:
    rows = _all(
        conn,
        """SELECT ps.*, s.name AS supplier FROM inv.product_setting ps
           LEFT JOIN inv.supplier s ON s.id = ps.supplier_id WHERE ps.workspace_id = :ws""",
        ws=workspace,
    )
    return {r["variant_id"]: r for r in rows}


def unit_costs(conn, workspace: UUID, as_of: date) -> list[dict]:
    """Latest COGS batch per product and store scope on or before `as_of`."""
    return _all(
        conn,
        """SELECT DISTINCT ON (variant_id, store_id) variant_id, store_id, unit_cost, currency
           FROM cost.cost_batch WHERE workspace_id = :ws AND deleted_at IS NULL
             AND receipt_date <= :d
           ORDER BY variant_id, store_id, receipt_date DESC, created_at DESC, id DESC""",
        ws=workspace,
        d=as_of,
    )


def snapshots(conn, workspace: UUID, warehouse_id, variant_id, since: date, until: date):
    return _all(
        conn,
        """SELECT day, available, reserved, damaged, prep FROM inv.stock_snapshot
           WHERE workspace_id = :ws AND warehouse_id = :wh AND variant_id = :v
             AND day BETWEEN :a AND :b ORDER BY day""",
        ws=workspace,
        wh=warehouse_id,
        v=variant_id,
        a=since,
        b=until,
    )


def on_hand_at(conn, workspace: UUID, warehouse_ids: list, day: date) -> list[dict]:
    """On-hand units (available + reserved + damaged + prep) per product at a day's close."""
    return _all(
        conn,
        """SELECT DISTINCT ON (warehouse_id, variant_id) warehouse_id, variant_id, day,
                  available + reserved + damaged + prep AS on_hand
           FROM inv.stock_snapshot WHERE workspace_id = :ws AND warehouse_id = ANY(:whs)
             AND day <= :d ORDER BY warehouse_id, variant_id, day DESC""",
        ws=workspace,
        whs=warehouse_ids,
        d=day,
    )


def movements(conn, workspace: UUID, warehouse_ids: list, since: date, until: date):
    return _all(
        conn,
        """SELECT warehouse_id, variant_id, day, kind, sum(qty) AS qty FROM inv.stock_movement
           WHERE workspace_id = :ws AND warehouse_id = ANY(:whs) AND day BETWEEN :a AND :b
           GROUP BY 1, 2, 3, 4""",
        ws=workspace,
        whs=warehouse_ids,
        a=since,
        b=until,
    )


def variant_labels(conn, workspace: UUID) -> dict:
    rows = _all(
        conn,
        """SELECT v.id, v.variant_sku AS sku, p.title FROM cost.product_variant v
           JOIN cost.product p ON p.id = v.product_id WHERE v.workspace_id = :ws""",
        ws=workspace,
    )
    return {r["id"]: r for r in rows}


def first_counts(conn, workspace: UUID, warehouse_ids: list, since: date, until: date):
    """The first stock count inside [since, until] per warehouse and product."""
    return _all(
        conn,
        """SELECT DISTINCT ON (warehouse_id, variant_id) warehouse_id, variant_id, day,
                  available + reserved + damaged + prep AS on_hand
           FROM inv.stock_snapshot WHERE workspace_id = :ws AND warehouse_id = ANY(:whs)
             AND day BETWEEN :a AND :b ORDER BY warehouse_id, variant_id, day""",
        ws=workspace,
        whs=warehouse_ids,
        a=since,
        b=until,
    )
