# ruff: noqa: E501
"""Product cost file import / export (SCR-023; F-C06, CALC-087): cost.import_batch, imported
cost.cost_batch rows and the identifier lookup. Sync functions over a run_sync connection."""

from sqlalchemy import text


def export_rows(conn, workspace):
    return conn.execute(
        text("""
        SELECT v.variant_sku, p.title, b.receipt_date, b.unit_cost, b.currency
        FROM cost.product_variant v JOIN cost.product p ON p.id = v.product_id
        LEFT JOIN LATERAL (SELECT receipt_date, unit_cost, currency FROM cost.cost_batch WHERE variant_id = v.id
          AND store_id IS NULL AND deleted_at IS NULL ORDER BY receipt_date DESC, created_at DESC, id DESC LIMIT 1) b ON true
        WHERE v.workspace_id = :ws AND v.deleted_at IS NULL ORDER BY v.variant_sku"""),
        {"ws": workspace},
    ).all()


def identifiers(conn, workspace):
    """(kind, identifier, variant id) rows, kind per CALC-087 IDENTIFIERS: internal and channel
    SKU ('sku'), Shopify variant gid ('variant_gid'), EAN and UPC barcodes (spec §3.6)."""
    return conn.execute(
        text("""SELECT 'sku', variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws AND deleted_at IS NULL
                UNION ALL SELECT 'sku', channel_sku, variant_id FROM cost.sku_map WHERE workspace_id = :ws
                UNION ALL SELECT 'variant_gid', shopify_variant_gid, variant_id FROM cost.sku_map WHERE workspace_id = :ws AND shopify_variant_gid IS NOT NULL
                UNION ALL SELECT 'ean', ean, variant_id FROM cost.sku_map WHERE workspace_id = :ws AND ean IS NOT NULL
                UNION ALL SELECT 'upc', upc, variant_id FROM cost.sku_map WHERE workspace_id = :ws AND upc IS NOT NULL"""),
        {"ws": workspace},
    ).all()


def lock_commits(conn, workspace) -> None:
    """Transaction-scoped lock serialising cost import commits of one workspace."""
    # ponytail: per-workspace lock; imports are rare, per-variant locks if that ever queues.
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('cost.import:' || :ws, 0))"),
        {"ws": str(workspace)},
    )


def applied_batches(conn, workspace, sha: str):
    return conn.execute(
        text("SELECT batches FROM cost.import_batch WHERE workspace_id = :ws AND file_sha256 = :s"),
        {"ws": workspace, "s": sha},
    ).scalar_one_or_none()


def batches_on(conn, workspace, variant_ids) -> dict:
    """Live all-store batches of these variants: {(variant_id, receipt_date): (unit_cost, currency)}.
    Manual entry refuses a second batch on the same date (BATCH_EXISTS); the import checks too."""
    if not variant_ids:
        return {}
    rows = conn.execute(
        text("""SELECT variant_id, receipt_date, unit_cost, currency FROM cost.cost_batch
                WHERE workspace_id = :ws AND variant_id = ANY(:vs) AND store_id IS NULL
                  AND deleted_at IS NULL"""),
        {"ws": workspace, "vs": list(variant_ids)},
    ).all()
    return {(r.variant_id, r.receipt_date): (r.unit_cost, r.currency) for r in rows}


def insert_batch(conn, params: dict) -> None:
    """params: ws, v, d, c, cur, src, cm."""
    conn.execute(
        text("""INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date, unit_cost, currency, source, comment)
                    VALUES (:ws, :v, 'period', :d, :c, :cur, :src, :cm)"""),
        params,
    )


def record_import(conn, params: dict) -> None:
    """params: ws, src, f, n, s, r, b, u."""
    conn.execute(
        text("""INSERT INTO cost.import_batch (workspace_id, source, feed_id, file_name, file_sha256, row_count, batches, created_by)
                VALUES (:ws, :src, :f, :n, :s, :r, :b, :u)"""),
        params,
    )


def history(conn, workspace):
    return conn.execute(
        text("""SELECT id, source, file_name, row_count, batches, created_at FROM cost.import_batch
                WHERE workspace_id = :ws ORDER BY created_at DESC LIMIT 50"""),
        {"ws": workspace},
    ).mappings()
