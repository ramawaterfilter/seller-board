"""inv.stock_movement rows written for other contexts (WP-31 F-M09)."""

from sqlalchemy import text


def insert(conn, params: dict) -> None:
    """params: ws, wh, v, day, kind, qty, ref, u."""
    conn.execute(
        text("""INSERT INTO inv.stock_movement (workspace_id, warehouse_id, variant_id, day,
                    kind, qty, reference, created_by)
                    VALUES (:ws, :wh, :v, :day, :kind, :qty, :ref, :u)"""),
        params,
    )
