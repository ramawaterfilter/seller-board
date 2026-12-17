"""Workspace settings, stores, legal entities and brands: revision-checked, audited writes.
Every write runs in one workspace transaction; a stale revision is 409 REVISION_CONFLICT."""

from uuid import UUID, uuid4

from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.repo import entities, stores
from app.workspace.repo import settings as workspace_rows
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

WORKSPACE_FIELDS = (
    "name",
    "reporting_currency",
    "fx_policy",
    "timezone",
    "period_start_day",
    "fiscal_year_start_month",
    "retention_months",
)
STORE_FIELDS = (
    "name",
    "channel",
    "market",
    "currency",
    "timezone",
    "period_start_day",
    "active",
    "legal_entity_id",
    "brand_id",
    "tax_basis",
)
LEGAL_ENTITY_FIELDS = ("name", "country", "active")
BRAND_FIELDS = ("name", "active")


def _changes(body: BaseModel, fields: tuple[str, ...]) -> dict:
    return {col: getattr(body, col) for col in fields if getattr(body, col) is not None}


async def get_settings(database, workspace) -> dict:
    async with database.transaction(workspace) as session:
        row = await workspace_rows.get(session, workspace)
    return dict(row)


async def update_settings(database, workspace, user, trace_id, body) -> dict:
    changes = _changes(body, WORKSPACE_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one setting to change.")
    async with database.transaction(workspace) as session:
        row = await workspace_rows.for_update(session, workspace)
        if row["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Workspace settings changed. Refresh before trying again."
            )
        await workspace_rows.update(session, changes, workspace)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="workspace.settings_updated",
            trace_id=trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = await workspace_rows.get(session, workspace)
    return dict(updated)


async def list_stores(database, workspace) -> list[dict]:
    async with database.transaction(workspace) as session:
        rows = await stores.list_for(session, workspace)
    return [dict(r) for r in rows]


async def create_store(database, workspace, user, trace_id, body) -> dict:
    store_id = uuid4()
    async with database.transaction(workspace) as session:
        if body.legal_entity_id is not None and not await entities.owned(
            session, "ws.legal_entity", body.legal_entity_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced legal entity was not found.")
        if body.brand_id is not None and not await entities.owned(
            session, "ws.brand", body.brand_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced brand was not found.")
        try:
            await stores.insert(
                session,
                {
                    "id": store_id,
                    "ws": workspace,
                    "name": body.name,
                    "channel": body.channel,
                    "market": body.market,
                    "currency": body.currency,
                    "timezone": body.timezone,
                    "period_start_day": body.period_start_day,
                    "legal_entity_id": body.legal_entity_id,
                    "brand_id": body.brand_id,
                },
            )
        except IntegrityError as exc:
            if "ux_store_workspace_name" not in str(exc.orig):
                raise
            raise AppError(
                409, "STORE_EXISTS", "A store with this name already exists in this workspace."
            ) from exc
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="store.created",
            trace_id=trace_id,
            entity_type="store",
            entity_id=str(store_id),
            after={"name": body.name, "channel": body.channel, "market": body.market},
        )
        row = await stores.get(session, store_id)
    return dict(row)


async def update_store(database, workspace, user, trace_id, store_id: UUID, body) -> dict:
    changes = _changes(body, STORE_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database.transaction(workspace) as session:
        row = await stores.for_update(session, store_id, workspace)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        if row["revision"] != body.revision:
            raise AppError(409, "REVISION_CONFLICT", "Store changed. Refresh before trying again.")
        if body.legal_entity_id is not None and not await entities.owned(
            session, "ws.legal_entity", body.legal_entity_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced legal entity was not found.")
        if body.brand_id is not None and not await entities.owned(
            session, "ws.brand", body.brand_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced brand was not found.")
        await stores.update(session, changes, store_id, workspace)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="store.updated",
            trace_id=trace_id,
            entity_type="store",
            entity_id=str(store_id),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = await stores.get(session, store_id)
    return dict(updated)


async def list_legal_entities(database, workspace) -> list[dict]:
    async with database.transaction(workspace) as session:
        rows = await entities.list_legal_entities(session, workspace)
    return [dict(r) for r in rows]


async def create_legal_entity(database, workspace, user, trace_id, body) -> dict:
    entity_id = uuid4()
    async with database.transaction(workspace) as session:
        try:
            await entities.insert_legal_entity(
                session, entity_id, workspace, body.name, body.country
            )
        except IntegrityError as exc:
            if "ux_legal_entity_workspace_name" not in str(exc.orig):
                raise
            raise AppError(
                409,
                "ENTITY_EXISTS",
                "A legal entity with this name already exists in this workspace.",
            ) from exc
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="legal_entity.created",
            trace_id=trace_id,
            entity_type="legal_entity",
            entity_id=str(entity_id),
            after={"name": body.name, "country": body.country},
        )
        row = await entities.get_legal_entity(session, entity_id)
    return dict(row)


async def update_legal_entity(database, workspace, user, trace_id, entity_id: UUID, body) -> dict:
    changes = _changes(body, LEGAL_ENTITY_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database.transaction(workspace) as session:
        row = await entities.fetch_for_update(session, "ws.legal_entity", entity_id, workspace)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Legal entity was not found.")
        if row["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Legal entity changed. Refresh before trying again."
            )
        await entities.apply_update(session, "ws.legal_entity", changes, entity_id, workspace)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="legal_entity.updated",
            trace_id=trace_id,
            entity_type="legal_entity",
            entity_id=str(entity_id),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = await entities.get_legal_entity(session, entity_id)
    return dict(updated)


async def list_brands(database, workspace) -> list[dict]:
    async with database.transaction(workspace) as session:
        rows = await entities.list_brands(session, workspace)
    return [dict(r) for r in rows]


async def create_brand(database, workspace, user, trace_id, body) -> dict:
    brand_id = uuid4()
    async with database.transaction(workspace) as session:
        try:
            await entities.insert_brand(session, brand_id, workspace, body.name)
        except IntegrityError as exc:
            if "ux_brand_workspace_name" not in str(exc.orig):
                raise
            raise AppError(
                409,
                "BRAND_EXISTS",
                "A brand with this name already exists in this workspace.",
            ) from exc
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="brand.created",
            trace_id=trace_id,
            entity_type="brand",
            entity_id=str(brand_id),
            after={"name": body.name},
        )
        row = await entities.get_brand(session, brand_id)
    return dict(row)


async def update_brand(database, workspace, user, trace_id, brand_id: UUID, body) -> dict:
    changes = _changes(body, BRAND_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database.transaction(workspace) as session:
        row = await entities.fetch_for_update(session, "ws.brand", brand_id, workspace)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Brand was not found.")
        if row["revision"] != body.revision:
            raise AppError(409, "REVISION_CONFLICT", "Brand changed. Refresh before trying again.")
        await entities.apply_update(session, "ws.brand", changes, brand_id, workspace)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="brand.updated",
            trace_id=trace_id,
            entity_type="brand",
            entity_id=str(brand_id),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = await entities.get_brand(session, brand_id)
    return dict(updated)


# For costing store settings (WP-13 / WP-35, CALC-082 / CALC-009): the caller locks, checks the
# revision and audits inside its own transaction; these only run the ws.store UPDATE.
async def set_store_shipping_policy(session, workspace, store_id, policy: str):
    return await stores.set_shipping_policy(session, workspace, store_id, policy)


def set_store_refund_settings(conn, workspace, store_id, revision: int, settings: dict):
    """-> new revision, or None when the revision is stale or the store is missing."""
    return stores.set_refund_settings(conn, workspace, store_id, revision, settings)
