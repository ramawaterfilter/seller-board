"""Warehouses, location mapping and stock feeds (WP-15). Reads need profit.read, changes
inventory.write (CSRF, demo read-only, audit, revisions). Feeds only read a published CSV."""

from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.errors import AppError
from app.inventory.api.common import READ, WRITE
from app.inventory.service import stock_feeds as service
from app.platform.audit import append_audit
from app.platform.http.deps import database, selected_workspace

router = APIRouter(prefix="/inventory", tags=["inventory"])
Kind = Literal["factory", "store", "3pl", "fba", "wfs", "other"]
Source = Literal["shopify", "feed"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WarehouseIn(Strict):
    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9-]{1,39}$")
    name: str = Field(min_length=1, max_length=120)
    kind: Kind
    stock_source: Source | None = None


class WarehousePatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: Kind | None = None
    stock_source: Source | None = None


class MappingIn(Strict):
    source: Literal["shopify_location", "3pl_file"]
    location: str = Field(min_length=1, max_length=120)
    warehouse_id: UUID | None  # None = not stock
    revision: int | None = None  # None = first mapping


class FeedIn(Strict):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(pattern=r"^https://", max_length=500)
    active: bool = True
    interval_minutes: int = Field(default=360, ge=15, le=10080)


class FeedPatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=80)
    url: str | None = Field(default=None, pattern=r"^https://", max_length=500)
    active: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=15, le=10080)


def _changes(body: BaseModel) -> dict:
    out = body.model_dump(exclude_unset=True, exclude={"revision"})
    if not out:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    if any(v is None for k, v in out.items() if k != "stock_source"):
        raise AppError(400, "VALIDATION_ERROR", "Fields cannot be cleared.")
    return out


async def _write(request, workspace, user, fn, action, entity, entity_id=None):
    """fn(conn) -> (before, after) in one transaction with its audit row."""
    async with database(request).transaction(workspace) as session:
        before, after = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=action,
            trace_id=request.state.trace_id,
            entity_type=entity,
            entity_id=str(entity_id or after.get("id") or after.get("location")),
            before={k: str(v) for k, v in (before or {}).items()},
            after={k: str(v) for k, v in after.items()},
        )
    return after


async def _read(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return await session.run_sync(fn)


@router.get("/locations")
async def locations(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    """Warehouses (with which source counts) and every seen location with its mapping."""
    return await _read(
        request,
        workspace,
        lambda c: {
            "warehouses": service.warehouses(c, workspace),
            "locations": service.locations(c, workspace),
        },
    )


@router.post("/warehouses", status_code=201)
async def create_warehouse(
    body: WarehouseIn, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await _write(
        request,
        workspace,
        user,
        lambda c: (None, service.create_warehouse(c, workspace, body.model_dump())),
        "inventory.warehouse_created",
        "warehouse",
    )


@router.patch("/warehouses/{warehouse_id}")
async def update_warehouse(
    warehouse_id: UUID,
    body: WarehousePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = _changes(body)
    return await _write(
        request,
        workspace,
        user,
        lambda c: service.update_warehouse(c, workspace, warehouse_id, body.revision, changes),
        "inventory.warehouse_updated",
        "warehouse",
        warehouse_id,
    )


@router.put("/locations")
async def map_location(
    body: MappingIn, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """Map a location to a warehouse, or mark it "not stock" (warehouse_id null)."""
    return await _write(
        request,
        workspace,
        user,
        lambda c: service.map_location(
            c, workspace, body.source, body.location, body.warehouse_id, body.revision
        ),
        "inventory.location_mapped",
        "location_map",
        f"{body.source}:{body.location}",
    )


@router.get("/stock-feeds")
async def list_feeds(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return {"items": await _read(request, workspace, lambda c: service.feeds(c, workspace))}


@router.post("/stock-feeds", status_code=201)
async def create_feed(
    body: FeedIn, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    return await _write(
        request,
        workspace,
        user,
        lambda c: (None, service.create_feed(c, workspace, user["id"], body.model_dump())),
        "stock_feed.created",
        "stock_feed",
    )


@router.patch("/stock-feeds/{feed_id}")
async def update_feed(
    feed_id: UUID,
    body: FeedPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = _changes(body)
    return await _write(
        request,
        workspace,
        user,
        lambda c: (None, service.update_feed(c, workspace, feed_id, body.revision, changes)),
        "stock_feed.updated",
        "stock_feed",
        feed_id,
    )


async def _run(request, workspace, user, feed_id: UUID, trigger: str) -> dict:
    feed = await _read(request, workspace, lambda c: service.feed(c, workspace, feed_id))
    if trigger == "manual" and not feed["active"]:
        raise AppError(409, "FEED_PAUSED", "Resume the feed before running it.")
    trace = getattr(request.state, "trace_id", None) or uuid4().hex
    return await service.run_feed(database(request), workspace, feed, user["id"], trigger, trace)


@router.post("/stock-feeds/{feed_id}/validate")
async def validate_feed(
    feed_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """Dry run: fetch and check every row; writes no stock (the check is kept in run history)."""
    return await _run(request, workspace, user, feed_id, "validate")


@router.post("/stock-feeds/{feed_id}/run")
async def run_feed(
    feed_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """Fetch now and apply all rows, or none when any row has a problem (see the result)."""
    return await _run(request, workspace, user, feed_id, "manual")
