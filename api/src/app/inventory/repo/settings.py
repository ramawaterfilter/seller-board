"""inv.product_setting rows: per-product planning settings (SCR-137)."""

from sqlalchemy import text

SETTING_FIELDS = (
    "supplier_id",
    "mfg_days",
    "ship_days",
    "buffer_days",
    "target_days",
    "safety_stock",
    "growth_pct",
    "season",
    "weights",
    "moq",
    "carton",
    "pipeline_basis",
)
EXISTS_VARIANT = """SELECT EXISTS (SELECT 1 FROM cost.product_variant
                    WHERE id = :v AND workspace_id = :ws)"""


async def variant_exists(session, workspace, variant_id) -> bool:
    return (
        await session.execute(text(EXISTS_VARIANT), {"ws": workspace, "v": variant_id})
    ).scalar_one()


async def get(session, workspace, variant_id):
    return (
        (
            await session.execute(
                text(
                    """SELECT * FROM inv.product_setting
                           WHERE workspace_id = :ws AND variant_id = :v"""
                ),
                {"ws": workspace, "v": variant_id},
            )
        )
        .mappings()
        .one_or_none()
    )


async def supplier_exists(session, workspace, supplier_id) -> bool:
    return (
        await session.execute(
            text("""SELECT EXISTS (SELECT 1 FROM inv.supplier WHERE id = :s
                            AND workspace_id = :ws AND deleted_at IS NULL)"""),
            {"ws": workspace, "s": supplier_id},
        )
    ).scalar_one()


async def lock_revision(session, workspace, variant_id):
    return (
        await session.execute(
            text("""SELECT revision FROM inv.product_setting
                        WHERE workspace_id = :ws AND variant_id = :v FOR UPDATE"""),
            {"ws": workspace, "v": variant_id},
        )
    ).scalar_one_or_none()


async def upsert(session, params: dict):
    """params: ws, v, user and every SETTING_FIELDS key."""
    cols = ", ".join(SETTING_FIELDS)
    vals = ", ".join(":" + k for k in SETTING_FIELDS)
    sets = ", ".join(f"{k} = EXCLUDED.{k}" for k in SETTING_FIELDS)
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO inv.product_setting (workspace_id, variant_id, updated_by, {cols})
            VALUES (:ws, :v, :user, {vals})
            ON CONFLICT (workspace_id, variant_id) DO UPDATE SET {sets},
              updated_by = EXCLUDED.updated_by, updated_at = now(),
              revision = inv.product_setting.revision + 1
            RETURNING *"""),
                params,
            )
        )
        .mappings()
        .one()
    )
