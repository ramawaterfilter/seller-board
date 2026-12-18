"""cost.product / cost.product_variant reads (SCR-020 COGS coverage) and the catalogue rows the
Shopify normaliser creates (cost.product, cost.product_variant, cost.sku_map)."""

from sqlalchemy import text


async def list_with_cogs(session, workspace, today):
    return (
        (
            await session.execute(
                text("""
            -- one pass over order history, grouped by the variant each line counts under (a
            -- merged duplicate's lines count under its target from effective_from; owner
            -- decision 2026-12-17), instead of one pass per catalogue variant
            WITH sold AS (
              SELECT ev.v AS variant_id, sum(l.qty_ordered) AS units_sold,
                     sum(l.qty_ordered) FILTER (WHERE NOT EXISTS (
                       SELECT 1 FROM cost.cost_batch b
                       WHERE b.variant_id = ev.v AND b.deleted_at IS NULL
                         AND (b.store_id IS NULL OR b.store_id = h.store_id)
                         AND b.receipt_date <= (h.order_ts AT TIME ZONE s.timezone)::date
                     )) AS units_missing
              FROM ledger.order_line l
              JOIN ledger.order_header h ON h.id = l.order_id
              JOIN ws.store s ON s.id = h.store_id
              CROSS JOIN LATERAL (SELECT CASE
                  WHEN EXISTS (SELECT 1 FROM cost.variant_merge m0 WHERE m0.deleted_at IS NULL)
                  THEN cost.effective_variant(h.workspace_id, l.variant_id,
                         (h.order_ts AT TIME ZONE s.timezone)::date)
                  ELSE l.variant_id END AS v OFFSET 0) ev
              WHERE h.workspace_id = :ws AND l.variant_id IS NOT NULL
              GROUP BY ev.v)
            SELECT p.id, p.internal_sku, p.title, p.tags, p.hidden, p.revision AS product_revision,
                   p.cogs_method,
                   v.id AS variant_id, v.variant_sku, cb.unit_cost, cb.currency, cb.receipt_date,
                   (SELECT count(*) FROM cost.cost_batch b
                     WHERE b.variant_id = v.id AND b.deleted_at IS NULL) AS batches,
                   coalesce(u.units_sold, 0) AS units_sold, coalesce(u.units_missing,
                     0) AS units_missing,
                   m.id AS merge_id, m.revision AS merge_revision, m.effective_from,
                   m.to_variant_id, tv.variant_sku AS to_sku, tp.title AS to_title,
                   (SELECT count(*) FROM cost.variant_merge x
                     WHERE x.to_variant_id = v.id AND x.deleted_at IS NULL) AS merged_from
            FROM cost.product p
            JOIN cost.product_variant v ON v.product_id = p.id
            LEFT JOIN LATERAL (
              SELECT b.unit_cost, b.currency, b.receipt_date FROM cost.cost_batch b
              WHERE b.variant_id = v.id AND b.deleted_at IS NULL AND b.store_id IS NULL
                AND b.receipt_date <= :today
              ORDER BY b.receipt_date DESC, b.created_at DESC, b.id DESC LIMIT 1) cb ON true
            LEFT JOIN cost.variant_merge m ON m.from_variant_id = v.id AND m.deleted_at IS NULL
            LEFT JOIN cost.product_variant tv ON tv.id = m.to_variant_id
            LEFT JOIN cost.product tp ON tp.id = tv.product_id
            LEFT JOIN sold u ON u.variant_id = v.id
            WHERE p.workspace_id = :ws AND p.deleted_at IS NULL AND v.deleted_at IS NULL
            ORDER BY p.title, v.variant_sku"""),
                {"ws": workspace, "today": today},
            )
        )
        .mappings()
        .all()
    )


async def variant(session, workspace, variant_id):
    return (
        (
            await session.execute(
                text("""
        SELECT v.id, v.variant_sku, p.title, p.cogs_method FROM cost.product_variant v
        JOIN cost.product p ON p.id = v.product_id
        WHERE v.id = :id AND v.workspace_id = :ws AND v.deleted_at IS NULL"""),
                {"id": variant_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


def hidden_variant_ids(conn, workspace) -> set:
    """Variants of hidden products (SCR-020 display filter); sync connection for run_sync."""
    return set(
        conn.execute(
            text("""
            SELECT v.id FROM cost.product_variant v JOIN cost.product p ON p.id = v.product_id
            WHERE p.workspace_id = :ws AND p.hidden AND p.deleted_at IS NULL"""),
            {"ws": workspace},
        ).scalars()
    )


# ---- catalogue rows the Shopify normaliser creates (sync, over its run_sync connection) -----
def upsert_product(conn, workspace, key, title):
    return conn.execute(
        text("""INSERT INTO cost.product (workspace_id, internal_sku, title)
                VALUES (:ws, :k, :t)
                ON CONFLICT (workspace_id, internal_sku)
                DO UPDATE SET updated_at = cost.product.updated_at
                RETURNING id"""),
        {"ws": workspace, "k": key, "t": title},
    ).scalar_one()


def upsert_variant(conn, workspace, product_id, key):
    return conn.execute(
        text("""INSERT INTO cost.product_variant (workspace_id, product_id, variant_sku)
                VALUES (:ws, :p, :k)
                ON CONFLICT (product_id, variant_sku)
                DO UPDATE SET updated_at = cost.product_variant.updated_at
                RETURNING id"""),
        {"ws": workspace, "p": product_id, "k": key},
    ).scalar_one()


def fill_barcodes(conn, store_id, channel_sku: str, ean: str | None, upc: str | None) -> None:
    """Fill EAN / UPC on the store's live map of that SKU; a value already set (manual or earlier)
    is never overwritten."""
    conn.execute(
        text("""UPDATE cost.sku_map
                SET ean = coalesce(ean, CAST(:ean AS text)), upc = coalesce(upc, CAST(:upc AS text))
                WHERE store_id = :s AND channel_sku = :k AND valid_to IS NULL
                  AND ((ean IS NULL AND CAST(:ean AS text) IS NOT NULL)
                       OR (upc IS NULL AND CAST(:upc AS text) IS NOT NULL))"""),
        {"s": store_id, "k": channel_sku, "ean": ean, "upc": upc},
    )


def add_sku_map(conn, params: dict):
    """-> id when added, None when the store already maps that SKU from that date."""
    return conn.execute(
        text("""INSERT INTO cost.sku_map (workspace_id, store_id, variant_id, channel_sku,
                  shopify_variant_gid, matched_by)
                VALUES (:ws, :s, :v, :k, :gid, :by)
                ON CONFLICT (store_id, channel_sku, valid_from) DO NOTHING
                RETURNING id"""),
        params,
    ).scalar_one_or_none()


async def store_exists(session, workspace, store_id) -> bool:
    return (
        await session.execute(
            text("SELECT 1 FROM ws.store WHERE id = :s AND workspace_id = :ws"),
            {"s": store_id, "ws": workspace},
        )
    ).first() is not None
