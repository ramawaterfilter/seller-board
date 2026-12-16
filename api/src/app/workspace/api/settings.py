from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.errors import AppError
from app.platform.audit import append_audit
from app.platform.http.deps import database, require_permission, selected_workspace
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

router = APIRouter(tags=["workspace settings"])
MANAGE = require_permission("users.manage", product="*", market="*")

Channel = Literal["amazon", "shopify", "b2b", "walmart", "ebay", "tiktok_shop", "other"]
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
SETTINGS_COLUMNS = (
    "id,name,reporting_currency,fx_policy,timezone,period_start_day,"
    "fiscal_year_start_month,retention_months,demo_mode,revision"
)
STORE_COLUMNS = (
    "id,name,channel,market,currency,timezone,period_start_day,active,"
    "legal_entity_id,brand_id,revision,refund_booking,refunded_cogs_policy,pending_returns_unsellable,"
    "tax_basis,shipping_policy"
)
LEGAL_ENTITY_COLUMNS = "id,name,country,active,revision"
BRAND_COLUMNS = "id,name,active,revision"


def _clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("must not contain control characters")
    return value


def _clean_code(value: str) -> str:
    value = value.strip().upper()
    if not value:
        raise ValueError("must not be blank")
    return value


def _known_timezone(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unknown IANA timezone") from exc
    return value


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    reporting_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    fx_policy: Literal["order", "posted", "settlement"] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    period_start_day: int | None = Field(default=None, ge=1, le=31)
    fiscal_year_start_month: int | None = Field(default=None, ge=1, le=12)
    # REQ-008: data retention 18-120 months; the PII window (<= 30 days) is fixed, not a setting.
    retention_months: int | None = Field(default=None, ge=18, le=120)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str | None) -> str | None:
        return _known_timezone(value)


class StoreBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    channel: Channel
    market: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    timezone: str = Field(min_length=1, max_length=64)
    period_start_day: int = Field(default=1, ge=1, le=31)
    legal_entity_id: UUID | None = None
    brand_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("market")
    @classmethod
    def _market(cls, value: str) -> str:
        return _clean_code(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str) -> str:
        cleaned = _known_timezone(value)
        assert cleaned is not None  # Field is required; guard keeps mypy honest.
        return cleaned


class StorePatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    channel: Channel | None = None
    market: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    period_start_day: int | None = Field(default=None, ge=1, le=31)
    active: bool | None = None
    legal_entity_id: UUID | None = None
    brand_id: UUID | None = None
    tax_basis: Literal["inclusive", "exclusive"] | None = None  # REQ-040

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)

    @field_validator("market")
    @classmethod
    def _market(cls, value: str | None) -> str | None:
        return None if value is None else _clean_code(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str | None) -> str | None:
        return _known_timezone(value)


class LegalEntityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    country: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("country")
    @classmethod
    def _country(cls, value: str) -> str:
        return _clean_code(value)


class LegalEntityPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    country: str | None = Field(default=None, min_length=1, max_length=64)
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)

    @field_validator("country")
    @classmethod
    def _country(cls, value: str | None) -> str | None:
        return None if value is None else _clean_code(value)


class BrandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)


class BrandPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)


def _changes(body: BaseModel, fields: tuple[str, ...]) -> dict:
    return {col: getattr(body, col) for col in fields if getattr(body, col) is not None}


async def _owned(session, table: str, row_id: UUID, workspace) -> bool:
    found = (
        await session.execute(
            text(f"SELECT 1 FROM {table} WHERE id=:id AND workspace_id=:ws"),
            {"id": row_id, "ws": workspace},
        )
    ).scalar_one_or_none()
    return found is not None


async def _fetch_for_update(session, table: str, row_id: UUID, workspace):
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


async def _apply_update(session, table: str, changes: dict, row_id: UUID, workspace) -> None:
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    await session.execute(
        text(
            f"UPDATE {table} SET {assignments}, revision=revision+1, updated_at=now() "
            "WHERE id=:id AND workspace_id=:ws"
        ),
        {**changes, "id": row_id, "ws": workspace},
    )


@router.get("/workspace/settings")
async def workspace_settings(request: Request, workspace=Depends(selected_workspace)):
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text(f"SELECT {SETTINGS_COLUMNS} FROM ws.workspace WHERE id=:id"),
                    {"id": workspace},
                )
            )
            .mappings()
            .one()
        )
    return dict(row)


@router.patch("/workspace/settings")
async def update_workspace_settings(
    body: SettingsBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    changes = _changes(body, WORKSPACE_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one setting to change.")
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("SELECT * FROM ws.workspace WHERE id=:id FOR UPDATE"),
                    {"id": workspace},
                )
            )
            .mappings()
            .one()
        )
        if row["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Workspace settings changed. Refresh before trying again."
            )
        assignments = ", ".join(f"{col}=:{col}" for col in changes)
        await session.execute(
            text(
                f"UPDATE ws.workspace SET {assignments}, revision=revision+1, "
                "updated_at=now() WHERE id=:id"
            ),
            {**changes, "id": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="workspace.settings_updated",
            trace_id=request.state.trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = (
            (
                await session.execute(
                    text(f"SELECT {SETTINGS_COLUMNS} FROM ws.workspace WHERE id=:id"),
                    {"id": workspace},
                )
            )
            .mappings()
            .one()
        )
    return dict(updated)


@router.get("/stores")
async def stores(request: Request, workspace=Depends(selected_workspace)):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(
                        f"SELECT {STORE_COLUMNS} FROM ws.store WHERE workspace_id=:ws ORDER BY name"
                    ),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {"stores": [dict(r) for r in rows]}


@router.post("/stores", status_code=201)
async def create_store(
    body: StoreBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    store_id = uuid4()
    async with database(request).transaction(workspace) as session:
        if body.legal_entity_id is not None and not await _owned(
            session, "ws.legal_entity", body.legal_entity_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced legal entity was not found.")
        if body.brand_id is not None and not await _owned(
            session, "ws.brand", body.brand_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced brand was not found.")
        try:
            await session.execute(
                text("""INSERT INTO ws.store
                  (id,workspace_id,name,channel,market,currency,timezone,period_start_day,
                   legal_entity_id,brand_id)
                  VALUES (:id,:ws,:name,:channel,:market,:currency,:timezone,:period_start_day,
                          :legal_entity_id,:brand_id)
                  RETURNING id"""),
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
            trace_id=request.state.trace_id,
            entity_type="store",
            entity_id=str(store_id),
            after={"name": body.name, "channel": body.channel, "market": body.market},
        )
        row = (
            (
                await session.execute(
                    text(f"SELECT {STORE_COLUMNS} FROM ws.store WHERE id=:id"),
                    {"id": store_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(row)


@router.patch("/stores/{store_id}")
async def update_store(
    store_id: UUID,
    body: StorePatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    changes = _changes(body, STORE_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("SELECT * FROM ws.store WHERE id=:id AND workspace_id=:ws FOR UPDATE"),
                    {"id": store_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        if row["revision"] != body.revision:
            raise AppError(409, "REVISION_CONFLICT", "Store changed. Refresh before trying again.")
        if body.legal_entity_id is not None and not await _owned(
            session, "ws.legal_entity", body.legal_entity_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced legal entity was not found.")
        if body.brand_id is not None and not await _owned(
            session, "ws.brand", body.brand_id, workspace
        ):
            raise AppError(404, "NOT_FOUND", "Referenced brand was not found.")
        assignments = ", ".join(f"{col}=:{col}" for col in changes)
        await session.execute(
            text(
                f"UPDATE ws.store SET {assignments}, revision=revision+1, "
                "updated_at=now() WHERE id=:id AND workspace_id=:ws"
            ),
            {**changes, "id": store_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="store.updated",
            trace_id=request.state.trace_id,
            entity_type="store",
            entity_id=str(store_id),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = (
            (
                await session.execute(
                    text(f"SELECT {STORE_COLUMNS} FROM ws.store WHERE id=:id"),
                    {"id": store_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(updated)


@router.get("/legal-entities")
async def legal_entities(request: Request, workspace=Depends(selected_workspace)):
    async with database(request).transaction(workspace) as session:
        rows = (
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
    return {"legal_entities": [dict(r) for r in rows]}


@router.post("/legal-entities", status_code=201)
async def create_legal_entity(
    body: LegalEntityBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    entity_id = uuid4()
    async with database(request).transaction(workspace) as session:
        try:
            await session.execute(
                text("""INSERT INTO ws.legal_entity(id,workspace_id,name,country)
                  VALUES (:id,:ws,:name,:country) RETURNING id"""),
                {"id": entity_id, "ws": workspace, "name": body.name, "country": body.country},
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
            trace_id=request.state.trace_id,
            entity_type="legal_entity",
            entity_id=str(entity_id),
            after={"name": body.name, "country": body.country},
        )
        row = (
            (
                await session.execute(
                    text(f"SELECT {LEGAL_ENTITY_COLUMNS} FROM ws.legal_entity WHERE id=:id"),
                    {"id": entity_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(row)


@router.patch("/legal-entities/{entity_id}")
async def update_legal_entity(
    entity_id: UUID,
    body: LegalEntityPatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    changes = _changes(body, LEGAL_ENTITY_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _fetch_for_update(session, "ws.legal_entity", entity_id, workspace)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Legal entity was not found.")
        if row["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Legal entity changed. Refresh before trying again."
            )
        await _apply_update(session, "ws.legal_entity", changes, entity_id, workspace)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="legal_entity.updated",
            trace_id=request.state.trace_id,
            entity_type="legal_entity",
            entity_id=str(entity_id),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = (
            (
                await session.execute(
                    text(f"SELECT {LEGAL_ENTITY_COLUMNS} FROM ws.legal_entity WHERE id=:id"),
                    {"id": entity_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(updated)


@router.get("/brands")
async def brands(request: Request, workspace=Depends(selected_workspace)):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(
                        f"SELECT {BRAND_COLUMNS} FROM ws.brand WHERE workspace_id=:ws ORDER BY name"
                    ),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {"brands": [dict(r) for r in rows]}


@router.post("/brands", status_code=201)
async def create_brand(
    body: BrandBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    brand_id = uuid4()
    async with database(request).transaction(workspace) as session:
        try:
            await session.execute(
                text(
                    "INSERT INTO ws.brand(id,workspace_id,name) VALUES (:id,:ws,:name) RETURNING id"
                ),
                {"id": brand_id, "ws": workspace, "name": body.name},
            )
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
            trace_id=request.state.trace_id,
            entity_type="brand",
            entity_id=str(brand_id),
            after={"name": body.name},
        )
        row = (
            (
                await session.execute(
                    text(f"SELECT {BRAND_COLUMNS} FROM ws.brand WHERE id=:id"),
                    {"id": brand_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(row)


@router.patch("/brands/{brand_id}")
async def update_brand(
    brand_id: UUID,
    body: BrandPatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    changes = _changes(body, BRAND_FIELDS)
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _fetch_for_update(session, "ws.brand", brand_id, workspace)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Brand was not found.")
        if row["revision"] != body.revision:
            raise AppError(409, "REVISION_CONFLICT", "Brand changed. Refresh before trying again.")
        await _apply_update(session, "ws.brand", changes, brand_id, workspace)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="brand.updated",
            trace_id=request.state.trace_id,
            entity_type="brand",
            entity_id=str(brand_id),
            before={col: row[col] for col in changes},
            after=changes,
        )
        updated = (
            (
                await session.execute(
                    text(f"SELECT {BRAND_COLUMNS} FROM ws.brand WHERE id=:id"),
                    {"id": brand_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(updated)
