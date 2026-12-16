"""Read model for customer economics: buyer identity per order.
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
