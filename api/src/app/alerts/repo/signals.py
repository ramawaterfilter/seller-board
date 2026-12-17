"""Read-only inputs of the alert checks (WP-17) that the profit book and inventory planner do
not carry: late purchase orders, daily ad spend (spend only), last order per store, and old
unmatched courier charges. Sync functions for run_sync connections."""

from sqlalchemy import text


def late_purchase_orders(conn, workspace, before):
    return conn.execute(
        text("""
            SELECT id, number, expected_on FROM inv.purchase_order WHERE workspace_id = :ws
              AND status IN ('ordered', 'shipped') AND expected_on < :d"""),
        {"ws": workspace, "d": before},
    ).mappings()


def daily_ad_spend(conn, workspace, ids, start, end):
    """(ad_account_id, store_id, day, spend) summed per account, store and day."""
    return conn.execute(
        text("""
            SELECT ad_account_id, store_id, day, sum(spend) FROM ads.ad_spend_day
            WHERE workspace_id = :ws AND store_id = ANY(:stores) AND day BETWEEN :a AND :b
            GROUP BY 1, 2, 3"""),
        {
            "ws": workspace,
            "stores": ids,
            "a": start,
            "b": end,
        },
    ).all()


def last_order_per_store(conn, workspace, ids):
    """(store id, name, latest order_ts) of stores with orders."""
    return conn.execute(
        text("""
            SELECT s.id, s.name, max(h.order_ts) FROM ws.store s
            JOIN ledger.order_header h ON h.store_id = s.id
            WHERE s.workspace_id = :ws AND s.id = ANY(:stores) GROUP BY 1, 2"""),
        {"ws": workspace, "stores": ids},
    ).all()


def unmatched_courier_before(conn, workspace, before) -> int:
    return conn.execute(
        text("""
            SELECT count(*) FROM ing.courier_charge WHERE workspace_id = :ws
              AND match_status IN ('unmatched', 'ambiguous') AND invoice_date < :d"""),
        {"ws": workspace, "d": before},
    ).scalar_one()


def dead_syncs(conn, workspace):
    """(connector id, shop domain, last provider error, finished_at) of connectors whose latest
    sync job is dead (RB-02). A later successful or manual sync clears it."""
    return conn.execute(
        text("""
            SELECT c.id, c.config->>'shop_domain', j.params->>'last_error', j.finished_at
            FROM ing.connector c
            CROSS JOIN LATERAL (SELECT state, error_code, params, finished_at FROM ing.sync_job
                                WHERE connector_id = c.id ORDER BY queued_at DESC LIMIT 1) j
            WHERE c.workspace_id = :ws AND j.state = 'failed' AND j.error_code = 'SYNC_DEAD'
            ORDER BY c.id"""),
        {"ws": workspace},
    ).all()
