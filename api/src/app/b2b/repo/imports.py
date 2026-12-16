# ruff: noqa: E501
"""b2b.import_batch (sha256-idempotent invoice files) and the code -> id lookups and duplicate
references an import validates against."""

from sqlalchemy import text


def code_ids(conn, workspace) -> tuple[dict, dict, set]:
    """(variant_sku -> id, warehouse code -> id, GST state codes)."""

    def ids(sql):
        return {r[0]: r[1] for r in conn.execute(text(sql), {"ws": workspace}).all()}

    variants = ids(
        "SELECT variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws AND deleted_at IS NULL"
    )
    warehouses = ids("SELECT code, id FROM inv.warehouse WHERE workspace_id = :ws")
    states = {r[0] for r in conn.execute(text("SELECT code FROM tax.gst_state")).all()}
    return variants, warehouses, states


def duplicate_refs(conn, workspace, refs: list):
    """Exact references already used by a live invoice or a channel order (CALC-100)."""
    return conn.execute(
        text("""
        SELECT external_ref AS ref, 'b2b_invoice' AS source FROM b2b.invoice
         WHERE workspace_id = :ws AND external_ref = ANY(:refs) AND status <> 'cancelled' AND deleted_at IS NULL
        UNION ALL
        SELECT upper(regexp_replace(external_reference, '\\s', '', 'g')), CASE WHEN channel = 'shopify'
               THEN 'shopify_draft_order' ELSE 'amazon_business_order' END
          FROM ledger.order_header WHERE workspace_id = :ws
           AND upper(regexp_replace(external_reference, '\\s', '', 'g')) = ANY(:refs)
           AND ((channel = 'shopify' AND sales_channel_detail = 'draft_orders') OR (channel = 'amazon' AND is_business_order))"""),
        {"ws": workspace, "refs": refs},
    ).all()


def committed_batch(conn, workspace, sha: str):
    return conn.execute(
        text("""SELECT id, row_count, documents FROM b2b.import_batch WHERE workspace_id = :ws
                AND kind = 'invoices' AND file_sha256 = :sha AND mode = 'commit'"""),
        {"ws": workspace, "sha": sha},
    ).first()


def insert_batch(conn, workspace, user_id, file_name: str, sha: str, rows: int, documents: int):
    return conn.execute(
        text("""INSERT INTO b2b.import_batch (workspace_id, kind, file_name, file_sha256, mode, status,
                row_count, documents, created_by) VALUES (:ws, 'invoices', :f, :sha, 'commit', 'committed',
                :rows, :docs, :u) RETURNING id"""),
        {
            "ws": workspace,
            "f": file_name,
            "sha": sha,
            "rows": rows,
            "docs": documents,
            "u": user_id,
        },
    ).scalar_one()


def history(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""SELECT id, file_name, row_count, documents, status, created_at FROM b2b.import_batch
                WHERE workspace_id = :ws ORDER BY created_at DESC LIMIT 50"""),
            {"ws": workspace},
        ).mappings()
    ]
