# ruff: noqa: E501
"""SQL of the Shopify raw -> ledger normaliser (sync functions over a run_sync connection).
Reads the latest raw version per object; writes the costing catalogue (cost.product,
cost.product_variant, cost.sku_map) and inv.stock_snapshot; ledger rows go through the ledger
writer service, never from here."""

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


def upsert_product(conn, workspace, key, title):
    return conn.execute(
        text("""INSERT INTO cost.product (workspace_id, internal_sku, title) VALUES (:ws, :k, :t)
                        ON CONFLICT (workspace_id, internal_sku) DO UPDATE SET updated_at = cost.product.updated_at
                        RETURNING id"""),
        {"ws": workspace, "k": key, "t": title},
    ).scalar_one()


def upsert_variant(conn, workspace, product_id, key):
    return conn.execute(
        text("""INSERT INTO cost.product_variant (workspace_id, product_id, variant_sku) VALUES (:ws, :p, :k)
                        ON CONFLICT (product_id, variant_sku) DO UPDATE SET updated_at = cost.product_variant.updated_at
                        RETURNING id"""),
        {"ws": workspace, "p": product_id, "k": key},
    ).scalar_one()


def add_sku_map(conn, params: dict):
    """-> id when added, None when the store already maps that SKU from that date."""
    return conn.execute(
        text("""INSERT INTO cost.sku_map (workspace_id, store_id, variant_id, channel_sku, shopify_variant_gid, matched_by)
                    VALUES (:ws, :s, :v, :k, :gid, :by) ON CONFLICT (store_id, channel_sku, valid_from) DO NOTHING
                    RETURNING id"""),
        params,
    ).scalar_one_or_none()


# ---- inventory ------------------------------------------------------------------------------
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


def upsert_snapshot(conn, params: dict) -> None:
    conn.execute(
        text("""INSERT INTO inv.stock_snapshot (workspace_id, warehouse_id, variant_id, day, available, reserved, source)
                    VALUES (:ws, :w, :v, :d, :a, :r, 'shopify') ON CONFLICT (warehouse_id, variant_id, day)
                    DO UPDATE SET available = EXCLUDED.available, reserved = EXCLUDED.reserved, source = EXCLUDED.source"""),
        params,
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
