"""Read model for customer economics: buyer identity per order and replenishment cycles.
Hashed customer ids only (no names, e-mails or addresses are stored anywhere, §4.2)."""

from uuid import UUID

from sqlalchemy import text


def order_buyers(conn, workspace: UUID, order_ids: list) -> dict:
    rows = conn.execute(
        text("""
        SELECT h.id, h.customer_id, s.market, s.id AS store_id, s.name AS store, s.channel,
               coalesce(b.name, 'Unassigned') AS brand,
               ((h.order_ts) AT TIME ZONE s.timezone)::date AS day
        FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
        LEFT JOIN ws.brand b ON b.id = s.brand_id
        WHERE h.workspace_id = :ws AND h.id = ANY(:ids)"""),
        {"ws": workspace, "ids": order_ids},
    ).mappings()
    return {str(r["id"]): dict(r) for r in rows}


def cycles(conn, workspace: UUID) -> list[dict]:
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
