"""Source-row counts behind a lineage drawer (SCR-129, REQ-081): the same ledger rows (and
inclusion rules) the book is built from; B2B only through b2b.v_posted_sales_fact."""

from datetime import date

from app.profit.repo import read
from sqlalchemy import text


def sources(conn, workspace, stores: list[dict], start: date, end: date) -> dict:
    """Ledger rows feeding the scope and period plus the first 20 order references by day."""
    empty = {
        "orders": 0,
        "order_lines": 0,
        "refunds": 0,
        "fee_events": 0,
        "ad_spend_days": 0,
        "b2b_lines": 0,
        "sample": [],
    }
    if not stores:
        return empty
    params = {
        "ws": workspace,
        "stores": [s["id"] for s in stores],
        "from": start,
        "to": end,
        "elim": any(s.get("group_view") for s in stores),
    }
    day = read.LOCAL_DAY.format(ts="h.order_ts")
    refund_day = (  # CALC-082 booking day, as refund_aggregates
        f"CASE WHEN s.refund_booking = 'order_date' AND h.id IS NOT NULL THEN {day} "
        f"ELSE {read.LOCAL_DAY.format(ts='r.posted_ts')} END"
    )
    orders = f"""FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
        WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND NOT {read.EXCLUDED}"""
    counts = (
        conn.execute(
            text(f"""
        SELECT
          (SELECT count(*) {orders}) AS orders,
          (SELECT count(*) FROM ledger.order_line l
             WHERE l.order_id IN (SELECT h.id {orders})) AS order_lines,
          (SELECT count(*) FROM ledger.refund_event r JOIN ws.store s ON s.id = r.store_id
             LEFT JOIN ledger.order_header h ON h.id = r.order_id
             LEFT JOIN ledger.order_line l ON l.id = r.order_line_id
             WHERE r.workspace_id = :ws AND r.store_id = ANY(:stores)
               AND {refund_day} BETWEEN :from AND :to AND NOT {read.EXCLUDED}
               AND NOT {read.FREE_ITEM_REMOVAL}) AS refunds,
          (SELECT count(*) FROM ledger.fee_event f JOIN ws.store s ON s.id = f.store_id
             LEFT JOIN ledger.order_header h ON h.id = f.order_id
             WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores)
               AND {read.LOCAL_DAY.format(ts="f.posted_ts")} BETWEEN :from AND :to
               AND NOT {read.COSTS_DROPPED}) AS fee_events,
          (SELECT count(DISTINCT (ad_account_id, day)) FROM ads.ad_spend_day
             WHERE workspace_id = :ws AND store_id = ANY(:stores)
               AND day BETWEEN :from AND :to) AS ad_spend_days,
          (SELECT count(*) FROM b2b.v_posted_sales_fact f
             WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores)
               AND f.day BETWEEN :from AND :to
               AND NOT (CAST(:elim AS boolean) AND f.counterparty_legal_entity_id IS NOT NULL))
             AS b2b_lines"""),
            params,
        )
        .mappings()
        .one()
    )
    sample = conn.execute(
        text(
            f"SELECT h.external_order_id AS ref, {day} AS day {orders} "
            "ORDER BY h.order_ts, h.id LIMIT 20"
        ),
        params,
    ).mappings()
    return {
        **{k: int(v) for k, v in counts.items()},
        "sample": [{"kind": "order", "ref": r["ref"], "day": r["day"]} for r in sample],
    }
