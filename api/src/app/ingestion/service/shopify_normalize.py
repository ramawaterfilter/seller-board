# ruff: noqa: E501
"""Shopify raw -> ledger normalisation (WP-12 / WP-35; spec §4.1-§4.2). Sync functions over a
SQLAlchemy session (run_sync). Reads only the latest raw version of each object (raw stays
append-only), so running it again is a no-op and a rebuild replays from raw. Writes through the
ledger writer (revisions, idempotent lines and refunds), the costing catalogue (product,
variant, SKU map by Shopify variant id) and inventory snapshots through the location map
(CALC-092: each mapped location counts once in its warehouse pool)."""

import json
from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from app.errors import AppError
from app.ingestion.domain.shopify_map import map_order
from app.ledger.service.writer import StoreRef, WriteResult, write_order, write_refund
from sqlalchemy import text

LATEST = """SELECT DISTINCT ON (external_id) id, external_id, body FROM ing.raw_payload
            WHERE workspace_id = :ws AND connector_id = :c AND object_type = :kind
            ORDER BY external_id, received_at DESC"""


def _latest(conn, workspace, connector_id, kind) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text(LATEST), {"ws": workspace, "c": connector_id, "kind": kind}
        ).mappings()
    ]


def store_for(conn, workspace, connector_id) -> tuple[dict, StoreRef]:
    row = (
        conn.execute(
            text("""SELECT c.id AS connector_id, c.store_id, s.channel, s.legal_entity_id, s.timezone, s.currency, s.tax_basis
                FROM ing.connector c LEFT JOIN ws.store s ON s.id = c.store_id
                WHERE c.id = :c AND c.workspace_id = :ws"""),
            {"c": connector_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Connection was not found.")
    if row["store_id"] is None:
        raise AppError(409, "CONNECTOR_NOT_LINKED", "Link this connection to a store first.")
    if row["legal_entity_id"] is None:
        raise AppError(
            409, "STORE_ENTITY_MISSING", "Give the store a legal entity in Account settings first."
        )
    if row["channel"] != "shopify":
        raise AppError(
            409, "STORE_CHANNEL_MISMATCH", "A Shopify connection must feed a Shopify store."
        )
    return dict(row), StoreRef(
        row["store_id"], workspace, "shopify", row["legal_entity_id"], connector_id
    )


def catalogue(conn, workspace, connector_id, store: StoreRef) -> dict:
    """Products and variants -> cost catalogue; SKU map keyed by SKU (variant id when the SKU is
    blank) and carrying the Shopify variant id. An existing internal SKU is reused, never copied."""
    titles = {
        r["external_id"]: r["body"].get("title") or ""
        for r in _latest(conn, workspace, connector_id, "product")
    }
    mapped = created = 0
    for r in _latest(conn, workspace, connector_id, "variant"):
        body = r["body"]
        key = (body.get("sku") or r["external_id"])[:120]
        title = titles.get((body.get("product") or {}).get("id"), "") or key
        if body.get("title") and body["title"] != "Default Title":
            title = f"{title} · {body['title']}"
        variant = conn.execute(
            text(
                "SELECT id FROM cost.product_variant WHERE workspace_id = :ws AND variant_sku = :k AND deleted_at IS NULL LIMIT 1"
            ),
            {"ws": workspace, "k": key},
        ).scalar_one_or_none()
        if variant is None:
            product = conn.execute(
                text("""INSERT INTO cost.product (workspace_id, internal_sku, title) VALUES (:ws, :k, :t)
                        ON CONFLICT (workspace_id, internal_sku) DO UPDATE SET updated_at = cost.product.updated_at
                        RETURNING id"""),
                {"ws": workspace, "k": key, "t": title[:300]},
            ).scalar_one()
            variant = conn.execute(
                text("""INSERT INTO cost.product_variant (workspace_id, product_id, variant_sku) VALUES (:ws, :p, :k)
                        ON CONFLICT (product_id, variant_sku) DO UPDATE SET updated_at = cost.product_variant.updated_at
                        RETURNING id"""),
                {"ws": workspace, "p": product, "k": key},
            ).scalar_one()
            created += 1
        done = conn.execute(
            text("""INSERT INTO cost.sku_map (workspace_id, store_id, variant_id, channel_sku, shopify_variant_gid, matched_by)
                    VALUES (:ws, :s, :v, :k, :gid, :by) ON CONFLICT (store_id, channel_sku, valid_from) DO NOTHING
                    RETURNING id"""),
            {
                "ws": workspace,
                "s": store.id,
                "v": variant,
                "k": key,
                "gid": r["external_id"],
                "by": "sku" if body.get("sku") else "shopify_variant_id",
            },
        ).scalar_one_or_none()
        mapped += done is not None
    return {"variants_created": created, "sku_maps_added": mapped}


def inventory(conn, workspace, connector_id, store: StoreRef, day) -> dict:
    """Latest inventory levels -> one snapshot per warehouse and variant for the store's day."""
    variant_of_item = {}
    for r in _latest(conn, workspace, connector_id, "variant"):
        item = (r["body"].get("inventoryItem") or {}).get("id")
        if item:
            variant_of_item[item] = r["external_id"]
    sku_map = dict(
        conn.execute(
            text(
                "SELECT shopify_variant_gid, variant_id FROM cost.sku_map WHERE workspace_id = :ws AND store_id = :s AND shopify_variant_gid IS NOT NULL"
            ),
            {"ws": workspace, "s": store.id},
        ).all()
    )
    locations = dict(
        conn.execute(
            text(
                "SELECT location, warehouse_id FROM inv.location_map WHERE workspace_id = :ws AND source = 'shopify_location'"
            ),
            {"ws": workspace},
        ).all()
    )
    totals: dict = defaultdict(lambda: [0, 0])
    unmapped_locations, unmapped_items = set(), 0
    for r in _latest(conn, workspace, connector_id, "inventory_level"):
        body = r["body"]
        warehouse = locations.get(body["location"]["name"])
        variant = sku_map.get(variant_of_item.get(body.get("parent_id")))
        if warehouse is None:
            unmapped_locations.add(body["location"]["name"])
            continue
        if variant is None:
            unmapped_items += 1
            continue
        q = {x["name"]: int(x["quantity"] or 0) for x in body.get("quantities") or []}
        totals[(warehouse, variant)][0] += max(0, q.get("available", 0))
        totals[(warehouse, variant)][1] += max(0, q.get("committed", 0))
    for (warehouse, variant), (available, reserved) in totals.items():
        conn.execute(
            text("""INSERT INTO inv.stock_snapshot (workspace_id, warehouse_id, variant_id, day, available, reserved, source)
                    VALUES (:ws, :w, :v, :d, :a, :r, 'shopify') ON CONFLICT (warehouse_id, variant_id, day)
                    DO UPDATE SET available = EXCLUDED.available, reserved = EXCLUDED.reserved, source = EXCLUDED.source"""),
            {
                "ws": workspace,
                "w": warehouse,
                "v": variant,
                "d": day,
                "a": available,
                "r": reserved,
            },
        )
    return {
        "snapshots": len(totals),
        "unmapped_locations": sorted(unmapped_locations),
        "unmapped_items": unmapped_items,
    }


def orders(conn, workspace, connector_id, store: StoreRef, tax_inclusive: bool) -> dict:
    lines_by_order: dict = defaultdict(list)
    for r in _latest(conn, workspace, connector_id, "order_line"):
        lines_by_order[r["body"].get("parent_id")].append(r["body"])
    done = dict(
        conn.execute(
            text(
                "SELECT external_order_id, raw_payload_id FROM ledger.order_header WHERE workspace_id = :ws AND store_id = :s"
            ),
            {"ws": workspace, "s": store.id},
        ).all()
    )
    result, flags = WriteResult(), defaultdict(int)
    written = skipped = refunds = invalid = 0
    for r in _latest(conn, workspace, connector_id, "order"):
        if done.get(r["external_id"]) == r["id"]:
            skipped += 1
            continue
        try:
            order, refund_facts, order_flags = map_order(
                r["body"], lines_by_order.get(r["external_id"], []), tax_inclusive
            )
        except (ValueError, KeyError, TypeError):
            invalid += 1  # an order without lines or with malformed money stays in raw, reported
            continue
        for f in order_flags:
            flags[f] += 1
        write_order(conn, store, order, r["id"], "ingest", result)
        for refund in refund_facts:
            write_refund(conn, store, refund, r["id"], "ingest", result)
            refunds += 1
        written += 1
    return {
        "orders_written": written,
        "orders_unchanged": skipped,
        "orders_invalid": invalid,
        "refund_rows": refunds,
        "unmapped_skus": sorted(result.unmapped_skus),
        "flags": dict(flags),
    }


def normalize(conn, workspace, connector_id: UUID, today=None) -> dict:
    """Catalogue first (so lines map to variants), then inventory, then orders and refunds."""
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})
    row, store = store_for(conn, workspace, connector_id)
    day = today or datetime.now(UTC).astimezone(ZoneInfo(row["timezone"])).date()
    summary = {
        "catalogue": catalogue(conn, workspace, connector_id, store),
        "inventory": inventory(conn, workspace, connector_id, store, day),
        "orders": orders(conn, workspace, connector_id, store, row["tax_basis"] != "exclusive"),
        "day": day.isoformat(),
    }
    conn.execute(
        text("""UPDATE ing.connector SET normalized_at = now(), normalize_summary = CAST(:s AS jsonb)
                WHERE id = :c AND workspace_id = :ws"""),
        {"s": json.dumps(summary), "c": connector_id, "ws": workspace},
    )
    return summary


def reconciliation(conn, workspace, connector_id) -> list[dict]:
    """Parallel-run check (WP-34): per store-local day, orders and totals in raw (latest
    versions) against the ledger. A difference means raw not yet normalised or rejected."""
    row, store = store_for(conn, workspace, connector_id)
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
            {"ws": workspace, "c": connector_id, "s": store.id, "tz": row["timezone"]},
        ).mappings()
    ]
