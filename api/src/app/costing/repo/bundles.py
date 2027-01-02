# ruff: noqa: E501
"""cost.bundle_component and the derived bundle batches in cost.cost_batch (SCR-024, CALC-005).
Sync functions over a run_sync connection."""

from sqlalchemy import text


def cost_at(conn, workspace, variant, day):
    return conn.execute(
        text("""SELECT unit_cost, currency FROM cost.cost_batch WHERE workspace_id = :ws AND variant_id = :v
                AND store_id IS NULL AND deleted_at IS NULL AND receipt_date <= :d ORDER BY receipt_date DESC, created_at DESC, id DESC LIMIT 1"""),
        {"ws": workspace, "v": variant, "d": day},
    ).first()


def retire_derived(conn, workspace, bundle_variant, after=None) -> None:
    """Retire the bundle's derived batches; `after`: only those dated after it (REQ-174: a batch
    dated in a closed month stays, the period guard would refuse touching it)."""
    conn.execute(
        text("""UPDATE cost.cost_batch SET deleted_at = now(), revision = revision + 1
                WHERE workspace_id = :ws AND bundle_of = :b AND source = 'bundle' AND deleted_at IS NULL
                  AND (CAST(:after AS date) IS NULL OR receipt_date > CAST(:after AS date))"""),
        {"ws": workspace, "b": bundle_variant, "after": after},
    )


def components(conn, workspace, bundle_variant):
    return conn.execute(
        text(
            "SELECT component_variant_id, units FROM cost.bundle_component WHERE workspace_id = :ws AND bundle_variant_id = :b"
        ),
        {"ws": workspace, "b": bundle_variant},
    ).all()


def cost_days(conn, workspace, variants: list):
    return (
        conn.execute(
            text("""SELECT DISTINCT receipt_date FROM cost.cost_batch WHERE workspace_id = :ws AND store_id IS NULL
                AND deleted_at IS NULL AND variant_id = ANY(:vs) ORDER BY 1"""),
            {"ws": workspace, "vs": variants},
        )
        .scalars()
        .all()
    )


def insert_derived(conn, params: dict) -> None:
    """params: ws, b, d, c, cur."""
    conn.execute(
        text("""INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date, unit_cost, currency, source,
                    bundle_of, comment) VALUES (:ws, :b, 'period', :d, :c, :cur, 'bundle', :b, 'Derived from components')"""),
        params,
    )


def bundles_containing(conn, workspace, component_variant):
    return (
        conn.execute(
            text(
                "SELECT DISTINCT bundle_variant_id FROM cost.bundle_component WHERE workspace_id = :ws AND component_variant_id = :v"
            ),
            {"ws": workspace, "v": component_variant},
        )
        .scalars()
        .all()
    )


def all_components(conn, workspace):
    return (
        conn.execute(
            text("""
        SELECT c.bundle_variant_id, bv.variant_sku AS bundle_sku, bp.title AS bundle_title, c.component_variant_id,
               cv.variant_sku AS component_sku, cp.title AS component_title, c.units
        FROM cost.bundle_component c
        JOIN cost.product_variant bv ON bv.id = c.bundle_variant_id JOIN cost.product bp ON bp.id = bv.product_id
        JOIN cost.product_variant cv ON cv.id = c.component_variant_id JOIN cost.product cp ON cp.id = cv.product_id
        WHERE c.workspace_id = :ws ORDER BY bv.variant_sku, cv.variant_sku"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )


def known_variants(conn, workspace, ids: list):
    return (
        conn.execute(
            text(
                "SELECT id FROM cost.product_variant WHERE workspace_id = :ws AND id = ANY(:ids) AND deleted_at IS NULL"
            ),
            {"ws": workspace, "ids": ids},
        )
        .scalars()
        .all()
    )


def any_bundle(conn, workspace, ids: list):
    return conn.execute(
        text(
            "SELECT 1 FROM cost.bundle_component WHERE workspace_id = :ws AND bundle_variant_id = ANY(:ids) LIMIT 1"
        ),
        {"ws": workspace, "ids": ids},
    ).first()


def clear_components(conn, workspace, bundle_variant) -> None:
    conn.execute(
        text(
            "DELETE FROM cost.bundle_component WHERE workspace_id = :ws AND bundle_variant_id = :b"
        ),
        {"ws": workspace, "b": bundle_variant},
    )


def insert_component(conn, params: dict) -> None:
    """params: ws, b, c, u, by."""
    conn.execute(
        text("""INSERT INTO cost.bundle_component (workspace_id, bundle_variant_id, component_variant_id, units, updated_by)
                    VALUES (:ws, :b, :c, :u, :by)"""),
        params,
    )


def flag_bundle(conn, workspace, bundle_variant, is_bundle: bool) -> None:
    conn.execute(
        text("""UPDATE cost.product SET is_bundle = :is_b, updated_at = now(), revision = revision + 1
                WHERE id = (SELECT product_id FROM cost.product_variant WHERE id = :b) AND workspace_id = :ws"""),
        {"is_b": is_bundle, "b": bundle_variant, "ws": workspace},
    )
