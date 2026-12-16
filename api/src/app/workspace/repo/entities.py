"""ws.legal_entity and ws.brand rows, plus the owned-row helpers shared with store links.
`table` is always a literal from the service (ws.legal_entity / ws.brand), never input."""

from uuid import UUID

from sqlalchemy import text

LEGAL_ENTITY_COLUMNS = "id,name,country,active,revision"
BRAND_COLUMNS = "id,name,active,revision"


async def owned(session, table: str, row_id: UUID, workspace) -> bool:
    found = (
        await session.execute(
            text(f"SELECT 1 FROM {table} WHERE id=:id AND workspace_id=:ws"),
            {"id": row_id, "ws": workspace},
        )
    ).scalar_one_or_none()
    return found is not None


async def fetch_for_update(session, table: str, row_id: UUID, workspace):
    return (
        (
            await session.execute(
                text(f"SELECT * FROM {table} WHERE id=:id AND workspace_id=:ws FOR UPDATE"),
                {"id": row_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def apply_update(session, table: str, changes: dict, row_id: UUID, workspace) -> None:
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    await session.execute(
        text(
            f"UPDATE {table} SET {assignments}, revision=revision+1, updated_at=now() "
            "WHERE id=:id AND workspace_id=:ws"
        ),
        {**changes, "id": row_id, "ws": workspace},
    )


async def list_legal_entities(session, workspace):
    return (
        (
            await session.execute(
                text(
                    f"SELECT {LEGAL_ENTITY_COLUMNS} FROM ws.legal_entity "
                    "WHERE workspace_id=:ws ORDER BY name"
                ),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert_legal_entity(session, entity_id, workspace, name, country) -> None:
    await session.execute(
        text("""INSERT INTO ws.legal_entity(id,workspace_id,name,country)
                  VALUES (:id,:ws,:name,:country) RETURNING id"""),
        {"id": entity_id, "ws": workspace, "name": name, "country": country},
    )


async def get_legal_entity(session, entity_id):
    return (
        (
            await session.execute(
                text(f"SELECT {LEGAL_ENTITY_COLUMNS} FROM ws.legal_entity WHERE id=:id"),
                {"id": entity_id},
            )
        )
        .mappings()
        .one()
    )


async def list_brands(session, workspace):
    return (
        (
            await session.execute(
                text(f"SELECT {BRAND_COLUMNS} FROM ws.brand WHERE workspace_id=:ws ORDER BY name"),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert_brand(session, brand_id, workspace, name) -> None:
    await session.execute(
        text("INSERT INTO ws.brand(id,workspace_id,name) VALUES (:id,:ws,:name) RETURNING id"),
        {"id": brand_id, "ws": workspace, "name": name},
    )


async def get_brand(session, brand_id):
    return (
        (
            await session.execute(
                text(f"SELECT {BRAND_COLUMNS} FROM ws.brand WHERE id=:id"),
                {"id": brand_id},
            )
        )
        .mappings()
        .one()
    )
