"""ws.store rows (channel, market, currency, timezone, entity and brand links)."""

from sqlalchemy import text

STORE_COLUMNS = (
    "id,name,channel,market,currency,timezone,period_start_day,active,"
    "legal_entity_id,brand_id,revision,refund_booking,refunded_cogs_policy,pending_returns_unsellable,"
    "tax_basis,shipping_policy"
)


async def list_for(session, workspace):
    return (
        (
            await session.execute(
                text(f"SELECT {STORE_COLUMNS} FROM ws.store WHERE workspace_id=:ws ORDER BY name"),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, params: dict) -> None:
    """params: id, ws, name, channel, market, currency, timezone, period_start_day,
    legal_entity_id, brand_id (IntegrityError ux_store_workspace_name on a duplicate name)."""
    await session.execute(
        text("""INSERT INTO ws.store
                  (id,workspace_id,name,channel,market,currency,timezone,period_start_day,
                   legal_entity_id,brand_id)
                  VALUES (:id,:ws,:name,:channel,:market,:currency,:timezone,:period_start_day,
                          :legal_entity_id,:brand_id)
                  RETURNING id"""),
        params,
    )


async def get(session, store_id):
    return (
        (
            await session.execute(
                text(f"SELECT {STORE_COLUMNS} FROM ws.store WHERE id=:id"),
                {"id": store_id},
            )
        )
        .mappings()
        .one()
    )


async def for_update(session, store_id, workspace):
    return (
        (
            await session.execute(
                text("SELECT * FROM ws.store WHERE id=:id AND workspace_id=:ws FOR UPDATE"),
                {"id": store_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, changes: dict, store_id, workspace) -> None:
    """changes keys come from a fixed column allow-list (service STORE_FIELDS)."""
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    await session.execute(
        text(
            f"UPDATE ws.store SET {assignments}, revision=revision+1, "
            "updated_at=now() WHERE id=:id AND workspace_id=:ws"
        ),
        {**changes, "id": store_id, "ws": workspace},
    )
