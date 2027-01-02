"""Late actual payment fees (REQ-174, CALC-022): orders whose month closed with a rule estimate
and whose actual fee was recorded afterwards. The closed month keeps its estimate; the month the
fee posts to gets the actual (fee aggregates) plus a reversal of that estimate (this read)."""

from app.profit.repo.days import FEE_AFTER_CLOSE, FEE_DAY, ORDER_LOCAL
from app.profit.repo.read import COSTS_DROPPED, _rows


def late_fee_orders(conn, workspace, stores, start, end) -> list[dict]:
    """One row per order: the posting day of its first late actual fee (in range) and what the
    estimate needs. Orders that already had an actual fee before the close are left out (their
    closed month carries no estimate)."""
    return _rows(
        conn,
        f"""
        SELECT * FROM (
          SELECT DISTINCT ON (h.id) h.id AS order_id, h.store_id, {FEE_DAY} AS day,
                 {ORDER_LOCAL} AS order_day, h.payment_method, h.payment_gateway, h.order_total,
                 h.currency,
                 h.ship_country, h.ship_region
          FROM ledger.fee_event f
          JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id AND t.pnl_line = 'payment_fee'
          JOIN ledger.order_header h ON h.id = f.order_id
          JOIN ws.store s ON s.id = h.store_id
          WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores)
            AND {FEE_AFTER_CLOSE.format(f="f")} AND NOT {COSTS_DROPPED}
            AND NOT EXISTS (SELECT 1 FROM ledger.fee_event f2
                            JOIN ledger.fee_taxonomy t2 ON t2.id = f2.taxonomy_id
                            WHERE f2.order_id = h.id AND t2.pnl_line = 'payment_fee'
                              AND NOT {FEE_AFTER_CLOSE.format(f="f2")})
          ORDER BY h.id, f.recorded_at) x
        WHERE x.day BETWEEN :from AND :to""",
        workspace,
        stores,
        start,
        end,
    )
