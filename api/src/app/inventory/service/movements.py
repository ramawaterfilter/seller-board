"""Stock movements written by other contexts (WP-31 F-M09: B2B dispatch and sellable returns).
Shared physical stock is counted once per warehouse pool (CALC-092): a B2B dispatch from the
factory is a 'removed' movement on that warehouse, a sellable return an 'adjust' back in."""

from sqlalchemy import text


def record(conn, workspace, rows: list[dict]) -> int:
    """rows: {warehouse_id, variant_id, day, kind ('removed' | 'adjust'), qty (int), reference}."""
    for r in rows:
        conn.execute(
            text("""INSERT INTO inv.stock_movement (workspace_id, warehouse_id, variant_id, day,
                    kind, qty, reference, created_by)
                    VALUES (:ws, :wh, :v, :day, :kind, :qty, :ref, :u)"""),
            {
                "ws": workspace,
                "wh": r["warehouse_id"],
                "v": r["variant_id"],
                "day": r["day"],
                "kind": r["kind"],
                "qty": r["qty"],
                "ref": r["reference"],
                "u": r.get("user_id"),
            },
        )
    return len(rows)
