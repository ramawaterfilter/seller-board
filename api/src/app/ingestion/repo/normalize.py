# ruff: noqa: E501
"""SQL of the Shopify raw -> ledger normaliser (sync functions over a run_sync connection).
Reads the latest raw version per object. Catalogue rows (cost.product, cost.product_variant,
cost.sku_map), inv.stock_snapshot and ledger rows go through the costing, inventory and ledger
services, never from here."""

import json

from sqlalchemy import text

LATEST = """SELECT DISTINCT ON (external_id) id, external_id, body FROM ing.raw_payload
            WHERE workspace_id = :ws AND connector_id = :c AND object_type = :kind
            ORDER BY external_id, received_at DESC"""


def latest(conn, workspace, connector_id, kind) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text(LATEST), {"ws": workspace, "c": connector_id, "kind": kind}
        ).mappings()
    ]


def set_workspace(conn, workspace) -> None:
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})


def connector_store(conn, workspace, connector_id):
    return (
        conn.execute(
            text("""SELECT c.id AS connector_id, c.store_id, s.channel, s.legal_entity_id, s.timezone, s.currency, s.tax_basis
                FROM ing.connector c LEFT JOIN ws.store s ON s.id = c.store_id
                WHERE c.id = :c AND c.workspace_id = :ws"""),
            {"c": connector_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def save_summary(conn, workspace, connector_id, summary: dict) -> None:
    conn.execute(
        text("""UPDATE ing.connector SET normalized_at = now(), normalize_summary = CAST(:s AS jsonb)
                WHERE id = :c AND workspace_id = :ws"""),
        {"s": json.dumps(summary), "c": connector_id, "ws": workspace},
    )


# ---- catalogue ------------------------------------------------------------------------------
def variant_by_sku(conn, workspace, key):
    return conn.execute(
        text(
            "SELECT id FROM cost.product_variant WHERE workspace_id = :ws AND variant_sku = :k AND deleted_at IS NULL LIMIT 1"
        ),
        {"ws": workspace, "k": key},
    ).scalar_one_or_none()


# ---- inventory ------------------------------------------------------------------------------
def variants_by_channel_sku(conn, workspace, store_id) -> dict:
    """channel SKU -> variant (the SKU map keeps one row per SKU; several Shopify variants can
    share it, e.g. copies of a listing)."""
    return dict(
        conn.execute(
            text("""SELECT channel_sku, variant_id FROM cost.sku_map
                    WHERE workspace_id = :ws AND store_id = :s AND valid_to IS NULL"""),
            {"ws": workspace, "s": store_id},
        ).all()
    )


def variants_by_shopify_gid(conn, workspace, store_id) -> dict:
    return dict(
        conn.execute(
            text(
                "SELECT shopify_variant_gid, variant_id FROM cost.sku_map WHERE workspace_id = :ws AND store_id = :s AND shopify_variant_gid IS NOT NULL"
            ),
            {"ws": workspace, "s": store_id},
        ).all()
    )


def shopify_locations(conn, workspace) -> dict:
    return dict(
        conn.execute(
            text(
                "SELECT location, warehouse_id FROM inv.location_map WHERE workspace_id = :ws AND source = 'shopify_location'"
            ),
            {"ws": workspace},
        ).all()
    )


# ---- orders ---------------------------------------------------------------------------------
def written_orders(conn, workspace, store_id) -> dict:
    """external order id -> the raw payload id it was last written from."""
    return dict(
        conn.execute(
            text(
                "SELECT external_order_id, raw_payload_id FROM ledger.order_header WHERE workspace_id = :ws AND store_id = :s"
            ),
            {"ws": workspace, "s": store_id},
        ).all()
    )


def payment_fee_ids(conn, workspace, store_id) -> set:
    """Shopify Payments fee ids already in the ledger for the store (skip them on re-normalize)."""
    return set(
        conn.execute(
            text("""SELECT external_event_id FROM ledger.fee_event
                    WHERE workspace_id = :ws AND store_id = :s AND event_group = 'ShopifyPayments'"""),
            {"ws": workspace, "s": store_id},
        ).scalars()
    )


def orders_keyed_by_line_id(conn, workspace, store_id) -> set:
    """Orders with a line still keyed by its Shopify line id (custom items before names were
    fetched); normalize re-writes them once their raw lines carry the custom item name."""
    return set(
        conn.execute(
            text("""SELECT DISTINCT h.external_order_id FROM ledger.order_line l
                    JOIN ledger.order_header h ON h.id = l.order_id
                    WHERE h.workspace_id = :ws AND h.store_id = :s
                      AND l.channel_sku LIKE 'gid://shopify/LineItem/%'"""),
            {"ws": workspace, "s": store_id},
        ).scalars()
    )


def orders_with_unmapped(conn, workspace, store_id, skus: list[str]) -> set:
    """External ids of the store's orders that still have an unmatched line for these SKUs."""
    return set(
        conn.execute(
            text("""SELECT DISTINCT h.external_order_id FROM ledger.order_line l
                    JOIN ledger.order_header h ON h.id = l.order_id
                    WHERE h.workspace_id = :ws AND h.store_id = :s
                      AND l.variant_id IS NULL AND l.channel_sku = ANY(:skus)"""),
            {"ws": workspace, "s": store_id, "skus": skus},
        ).scalars()
    )


def reconciliation(conn, workspace, connector_id, store_id, tz) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
        WITH raw AS (
          SELECT DISTINCT ON (external_id) external_id, body FROM ing.raw_payload
          WHERE workspace_id = :ws AND connector_id = :c AND object_type = 'order'
          ORDER BY external_id, received_at DESC),
        r AS (SELECT ((body->>'createdAt')::timestamptz AT TIME ZONE :tz)::date AS day, count(*) AS raw_orders,
                     sum(COALESCE(body->'totalPriceSet'->'shopMoney'->>'amount', body->'currentTotalPriceSet'->'shopMoney'->>'amount')::numeric) AS raw_total
              FROM raw GROUP BY 1),
        l AS (SELECT (order_ts AT TIME ZONE :tz)::date AS day, count(*) AS ledger_orders, sum(order_total) AS ledger_total
              FROM ledger.order_header WHERE workspace_id = :ws AND store_id = :s GROUP BY 1)
        SELECT COALESCE(r.day, l.day) AS day, COALESCE(raw_orders, 0) AS raw_orders, COALESCE(ledger_orders, 0) AS ledger_orders,
               raw_total, ledger_total,
               COALESCE(raw_orders, 0) = COALESCE(ledger_orders, 0) AND raw_total IS NOT DISTINCT FROM ledger_total AS matched
        FROM r FULL JOIN l ON l.day = r.day ORDER BY 1 DESC LIMIT 120"""),
            {"ws": workspace, "c": connector_id, "s": store_id, "tz": tz},
        ).mappings()
    ]


def shopify_connector_of(conn, workspace, store_id):
    """The store's Shopify connection (None for other channels)."""
    return conn.execute(
        text("""SELECT id FROM ing.connector WHERE workspace_id = :ws AND store_id = :s
                AND connector_code = 'CON-05' ORDER BY created_at LIMIT 1"""),
        {"ws": workspace, "s": store_id},
    ).scalar_one_or_none()
