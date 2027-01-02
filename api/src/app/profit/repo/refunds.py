# ruff: noqa: E501
"""Refunds report read model (WP-07; SCR-034, F-D02): one row per refund line with the booking day
(CALC-082 store setting), the unit cost used at the sale and what happened to it (CALC-009)."""

from app.profit.repo.read import (
    EXCLUDED,
    FREE_ITEM_REMOVAL,
    LOCAL_DAY,
    ORDER_DAY,
    REFUND_DAY,
    REFUND_VARIANT,
    SHIPPED_QTY,
)
from sqlalchemy import text


def refund_rows(conn, workspace, stores, start, end) -> list[dict]:
    refund_day = LOCAL_DAY.format(ts="r.posted_ts")
    order_day = LOCAL_DAY.format(ts="h.order_ts")
    day = REFUND_DAY  # posted booking day, as the book (REQ-174)
    return [
        dict(r)
        for r in conn.execute(
            text(f"""
        SELECT r.id, {day} AS day, s.name AS store, s.refund_booking, s.refunded_cogs_policy, h.external_order_id,
               h.external_reference, h.order_name,
               {order_day} AS order_day, l.channel_sku AS sku, r.qty, r.return_condition, r.reason, r.currency,
               r.refunded_amount, r.refunded_shipping, r.refunded_tax, cb.unit_cost, cb.currency AS cost_currency,
               coalesce(p.unsellable_recovery_pct, 0) AS recovery_pct
        FROM ledger.refund_event r JOIN ws.store s ON s.id = r.store_id
        LEFT JOIN ledger.order_line l ON l.id = r.order_line_id
        LEFT JOIN ledger.order_header h ON h.id = r.order_id
        CROSS JOIN LATERAL (SELECT {REFUND_VARIANT} AS v OFFSET 0) ev
        LEFT JOIN cost.product_variant v ON v.id = ev.v
        LEFT JOIN cost.product p ON p.id = v.product_id
        LEFT JOIN LATERAL (
            SELECT b.unit_cost, b.currency FROM cost.cost_batch b
            WHERE b.workspace_id = r.workspace_id AND b.variant_id = ev.v
              AND (b.store_id IS NULL OR b.store_id = r.store_id) AND b.deleted_at IS NULL
              AND b.receipt_date <= coalesce({order_day}, {refund_day})
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC LIMIT 1) cb ON true
        WHERE r.workspace_id = :ws AND r.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND NOT {EXCLUDED} AND NOT {FREE_ITEM_REMOVAL}
        ORDER BY 2 DESC, h.external_order_id"""),  # every row: a cap would hide refunds from the totals
            {"ws": workspace, "stores": stores, "from": start, "to": end},
        ).mappings()
    ]


def units_sold(conn, workspace, stores, start, end) -> int:
    day = ORDER_DAY
    return int(
        conn.execute(
            text(f"""SELECT coalesce(sum({SHIPPED_QTY}), 0) FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
                 JOIN ws.store s ON s.id = h.store_id
                 WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to AND NOT {EXCLUDED}"""),
            {"ws": workspace, "stores": stores, "from": start, "to": end},
        ).scalar_one()
    )
