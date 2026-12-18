"""Read-only counts and source timestamps behind the SCR-130 data quality bar (F-B14, REQ-081).
params for the counts: ws, stores (ids), from, to. Day boundaries follow the profit read model."""

from sqlalchemy import text


def unclassified_fee_events(conn, params: dict) -> int:
    return conn.execute(
        text("""
        SELECT count(*) FROM ledger.fee_event f
        JOIN ws.store s ON s.id = f.store_id
        LEFT JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id
        WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores)
          AND (f.posted_ts AT TIME ZONE s.timezone)::date BETWEEN :from AND :to
          AND coalesce(t.pnl_line, 'unclassified') = 'unclassified'"""),
        params,
    ).scalar_one()


def unmatched_courier_charges(conn, params: dict) -> int:
    """The rows report.add_courier_unallocated keeps in totals."""
    return conn.execute(
        text("""
        SELECT count(*) FROM ing.courier_charge c
        WHERE c.workspace_id = :ws AND c.store_id = ANY(:stores)
          AND c.invoice_date BETWEEN :from AND :to AND c.matched_order_id IS NULL
          AND c.match_status IN ('unmatched', 'ambiguous', 'disputed')
          AND NOT EXISTS (SELECT 1 FROM ing.courier_invoice i WHERE i.id = c.courier_invoice_id
                          AND i.footing_status = 'unbalanced')"""),
        params,
    ).scalar_one()


def csv_ad_account_days(conn, params: dict) -> int:
    return conn.execute(
        text("""
        SELECT count(DISTINCT (ad_account_id, day)) FROM ads.ad_spend_day
        WHERE workspace_id = :ws AND store_id = ANY(:stores) AND day BETWEEN :from AND :to
          AND source = 'csv_upload'"""),
        params,
    ).scalar_one()


def unmapped_locations(conn, params: dict) -> int:
    """Current state, not period-bound: latest inventory level per Shopify object whose
    location has no inv.location_map row (shopify_normalize skips those levels)."""
    return conn.execute(
        text("""
        SELECT count(DISTINCT l.body->'location'->>'name') FROM (
          SELECT DISTINCT ON (r.connector_id, r.external_id) r.workspace_id, r.body
          FROM ing.raw_payload r JOIN ing.connector c ON c.id = r.connector_id
          WHERE r.workspace_id = :ws AND c.store_id = ANY(:stores)
            AND r.object_type = 'inventory_level'
          ORDER BY r.connector_id, r.external_id, r.received_at DESC) l
        WHERE NOT EXISTS (SELECT 1 FROM inv.location_map m
          WHERE m.workspace_id = l.workspace_id AND m.source = 'shopify_location'
            AND m.location = l.body->'location'->>'name')"""),
        params,
    ).scalar_one()


def store_sources(conn, workspace, ids):
    """Latest timestamp per SCR-114 store source (same SQL as diagnostics), scoped stores only."""
    return conn.execute(
        text("""
        SELECT now() AS as_of, s.id AS store_id, s.name AS store_name,
          (SELECT max(o.order_ts) FROM ledger.order_header o
            WHERE o.workspace_id = s.workspace_id AND o.store_id = s.id) AS orders,
          (SELECT max(f.posted_ts) FROM ledger.fee_event f
            WHERE f.workspace_id = s.workspace_id AND f.store_id = s.id) AS fees,
          (SELECT (max(a.day) + 1)::timestamp AT TIME ZONE s.timezone
             FROM ads.ad_spend_day a
            WHERE a.workspace_id = s.workspace_id AND a.store_id = s.id) AS ad_spend,
          (SELECT max(c.last_success_at) FROM ing.connector c
            WHERE c.workspace_id = s.workspace_id AND c.store_id = s.id) AS connector
        FROM ws.store s WHERE s.workspace_id = :ws AND s.id = ANY(:stores) ORDER BY s.name"""),
        {"ws": workspace, "stores": ids},
    ).mappings()


def unmapped_skus(conn, params: dict) -> list[dict]:
    """Order lines with no product (SKU_UNMAPPED) per store and channel SKU, by store-local order
    day: what a person maps on the missing data panel."""
    return [
        dict(r)
        for r in conn.execute(
            text("""
        SELECT h.store_id, coalesce(l.channel_sku, '') AS channel_sku,
               sum(l.qty_ordered) AS units, count(DISTINCT h.id) AS orders,
               min((h.order_ts AT TIME ZONE s.timezone)::date) AS first_day
        FROM ledger.order_line l JOIN ledger.order_header h ON h.id = l.order_id
        JOIN ws.store s ON s.id = h.store_id
        WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores) AND l.variant_id IS NULL
          AND (h.order_ts AT TIME ZONE s.timezone)::date BETWEEN :from AND :to
        GROUP BY 1, 2 ORDER BY units DESC, channel_sku LIMIT 500"""),
            params,
        ).mappings()
    ]
