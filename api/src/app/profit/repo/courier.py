"""Courier actual charges for the book (CALC-105, CALC-104; spec §3.8): matched charges per
order, unallocated cost on the invoice day, invoices held for footing."""

from app.profit.repo.days import COURIER_DAY, ORDER_DAY, RETURN_DAY
from app.profit.repo.read import APPLIED, COSTS_DROPPED, _rows


def courier_actuals(conn, workspace, stores, start, end, presence=False) -> list[dict]:
    """CALC-105 actual courier components per matched order and currency (positive costs).
    Shipping = forward + COD + other; returns = return + RTO. GST on charges is input tax,
    treated as recoverable until the entity setting exists (F2). Only orders the book can touch:
    posted in [start, end], or with a return posted there (its estimate is skipped for the
    actual). A charge matched after its order's month closed posts to the store's first open
    month instead (`late`, REQ-174): the closed month keeps the estimate and
    fulfilment.add_late_courier reverses it where the actual posts.
    presence=True: one row per store - when (earliest match) did its orders first carry each
    component? None: never. A store's orders without charges are COURIER_PARTIAL only from that
    moment, so a closed month gains no flag when the store's first courier file arrives later."""
    if presence:
        return _rows(
            conn,
            f"""
            SELECT h.store_id,
                   min(coalesce(c.matched_at, c.first_seen_at)) FILTER (
                     WHERE c.forward_charge + c.cod_charge + c.other_charge <> 0) AS shipping,
                   min(coalesce(c.matched_at, c.first_seen_at)) FILTER (
                     WHERE c.return_charge + c.rto_charge <> 0) AS returns
            FROM ing.courier_charge c
            JOIN ledger.order_header h ON h.id = c.matched_order_id
            JOIN ws.store s ON s.id = h.store_id
            WHERE {APPLIED.format(h="h")} AND h.workspace_id = :ws AND h.store_id = ANY(:stores)
              AND NOT {COSTS_DROPPED}
            GROUP BY 1""",
            workspace,
            stores,
            start,
            end,
        )
    day = COURIER_DAY
    late = f"({day} <> {ORDER_DAY})"
    window = f"""AND ({day} BETWEEN :from AND :to OR (NOT {late} AND EXISTS (
              SELECT 1 FROM ledger.refund_event r
              WHERE r.order_id = h.id AND {RETURN_DAY} BETWEEN :from AND :to)))"""
    return _rows(
        conn,
        f"""
        SELECT h.id AS order_id, h.store_id, {day} AS day, {late} AS late,
               h.ship_country, h.ship_region, c.currency,
               sum(c.forward_charge + c.cod_charge + c.other_charge) AS shipping,
               sum(c.return_charge + c.rto_charge) AS returns
        FROM ing.courier_charge c
        JOIN ledger.order_header h ON h.id = c.matched_order_id
        JOIN ws.store s ON s.id = h.store_id
        WHERE {APPLIED.format(h="h")} AND h.workspace_id = :ws AND h.store_id = ANY(:stores)
          AND NOT {COSTS_DROPPED} {window}
        GROUP BY 1, 2, 3, 4, 5, 6, 7""",
        workspace,
        stores,
        start,
        end,
    )


def courier_unallocated(conn, workspace, stores, start, end) -> list[dict]:
    """Unmatched / ambiguous courier cost (and disputed rows without an order) on the upload
    store's invoice-date day: never dropped (spec §3.8 step 4, like GV-011)."""
    return _rows(
        conn,
        """
        SELECT c.store_id, c.invoice_date AS day, c.currency,
               sum(c.forward_charge + c.return_charge + c.cod_charge + c.rto_charge
                   + c.other_charge) AS amount
        FROM ing.courier_charge c
        WHERE c.workspace_id = :ws AND c.store_id = ANY(:stores)
          AND c.invoice_date BETWEEN :from AND :to AND c.matched_order_id IS NULL
          AND c.match_status IN ('unmatched', 'ambiguous', 'disputed')
          AND NOT EXISTS (SELECT 1 FROM ing.courier_invoice i
                          WHERE i.id = c.courier_invoice_id AND i.footing_status = 'unbalanced')
        GROUP BY c.store_id, c.invoice_date, c.currency""",
        workspace,
        stores,
        start,
        end,
    )


def courier_held(conn, workspace, stores, start, end) -> list[dict]:
    """Invoices held for footing (COURIER_INVOICE_UNBALANCED): their rows are not applied."""
    return _rows(
        conn,
        """
        SELECT store_id, invoice_date AS day FROM ing.courier_invoice
        WHERE workspace_id = :ws AND store_id = ANY(:stores) AND footing_status = 'unbalanced'
          AND invoice_date BETWEEN :from AND :to""",
        workspace,
        stores,
        start,
        end,
    )
