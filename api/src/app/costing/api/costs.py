# ruff: noqa: E501
"""Products & COGS completion API (WP-09; SCR-022..025, REQ-023, REQ-025..027, REQ-166) and the
store refund settings (WP-07; CALC-009 / CALC-082). costing.read reads, costing.write writes
(CSRF, demo read-only, revisions, audit). A feed is fetched only on request ("Run now");
scheduled runs wait for the background worker."""

import asyncio
from datetime import date
from typing import Literal
from uuid import UUID

from app.costing.api.routes import READ, WRITE, money, workspace_today
from app.costing.service import costs, feed_fetch
from app.errors import AppError
from app.platform.audit import append_audit
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

router = APIRouter(tags=["costing"])
SIGNED = r"^-?\d{1,14}(\.\d{1,4})?$"
UNITS = r"^\d{1,10}(\.\d{1,4})?$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Element(Strict):
    element: Literal["purchase", "freight", "duty", "insurance", "inbound", "other"]
    amount: str = Field(pattern=SIGNED)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    element_date: date
    final: bool = False
    note: str | None = Field(default=None, max_length=200)


class Elements(Strict):
    revision: int
    units_received: str = Field(pattern=UNITS)
    duty_policy: Literal["in_cogs", "expense"] = "in_cogs"
    elements: list[Element] = Field(max_length=50)


class Component(Strict):
    variant_id: UUID
    units: str = Field(pattern=UNITS)


class Bundle(Strict):
    components: list[Component] = Field(max_length=30)


class ImportBody(Strict):
    mode: Literal["validate_only", "commit"]
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)


class FeedBody(Strict):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=9, max_length=500, pattern=r"^https://")
    active: bool = True


class FeedPatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=80)
    url: str | None = Field(default=None, min_length=9, max_length=500, pattern=r"^https://")
    active: bool | None = None


class RefundSettings(Strict):
    revision: int
    refund_booking: Literal["refund_date", "order_date"]
    refunded_cogs_policy: Literal["only_restocked", "zero_for_all"]
    pending_returns_unsellable: bool = True


async def _write(request, workspace, user, fn, action, entity_type, entity_id, after=None):
    async with database(request).transaction(workspace) as session:
        out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=action,
            trace_id=request.state.trace_id,
            entity_type=entity_type,
            entity_id=str(entity_id),
            after=jsonable_encoder(after) if after else None,
        )
    return out


@router.get("/landed-cost")
async def landed(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        rows = await session.run_sync(lambda c: costs.landed_batches(c, workspace))
    return {
        "items": [
            r
            | {
                "unit_cost": money(r["unit_cost"], r["currency"]),
                "units_received": None
                if r["units_received"] is None
                else format(r["units_received"], "f"),
                "elements": [
                    e | {"amount": money(e["amount"], e["currency"])} for e in r["elements"]
                ],
            }
            for r in rows
        ]
    }


@router.put("/cost-batches/{batch_id}/elements")
async def put_elements(
    batch_id: UUID,
    body: Elements,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    data["elements"] = [e.model_dump() for e in body.elements]
    out = await _write(
        request,
        workspace,
        user,
        lambda c: costs.set_elements(c, workspace, user["id"], batch_id, data),
        "cost_batch.landed_elements_set",
        "cost_batch",
        batch_id,
        after={"elements": len(data["elements"])},
    )
    return out | {"unit_cost": format(out["unit_cost"], "f")}


@router.get("/bundles")
async def bundles(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        today = await workspace_today(session, workspace)
        rows = await session.run_sync(lambda c: costs.list_bundles(c, workspace, today))
    return {
        "items": [
            b
            | {
                "unit_cost": money(b["unit_cost"], b["currency"]) if b["currency"] else None,
                "components": [
                    c
                    | {
                        "units": format(c["units"], "f"),
                        "unit_cost": money(c["unit_cost"], c["currency"])
                        if c["currency"]
                        else None,
                    }
                    for c in b["components"]
                ],
            }
            for b in rows
        ]
    }


@router.put("/bundles/{variant_id}")
async def put_bundle(
    variant_id: UUID,
    body: Bundle,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    comps = [c.model_dump() for c in body.components]
    return await _write(
        request,
        workspace,
        user,
        lambda c: costs.set_bundle(c, workspace, user["id"], variant_id, comps),
        "bundle.components_set",
        "product_variant",
        variant_id,
        after={"components": len(comps)},
    )


@router.get("/cost-import")
async def import_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = await session.run_sync(lambda c: costs.import_history(c, workspace))
    return {"items": rows, "columns": ["sku", "receipt_date", "unit_cost", "currency", "comment"]}


@router.post("/cost-import")
async def run_import(
    body: ImportBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    if body.mode == "validate_only":  # writes nothing, not even audit
        async with database(request).transaction(workspace) as session:
            return await session.run_sync(
                lambda c: costs.run_import(
                    c, workspace, user["id"], body.file_name, body.content, body.mode
                )
            )
    return await _write(
        request,
        workspace,
        user,
        lambda c: costs.run_import(
            c, workspace, user["id"], body.file_name, body.content, body.mode
        ),
        "cost_import.committed",
        "workspace",
        workspace,
        after={"file": body.file_name},
    )


@router.get("/cost-export")
async def export(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        body = await session.run_sync(lambda c: costs.export_csv(c, workspace))
    return Response(
        "﻿" + body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="product-costs.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/cogs-feeds")
async def feeds(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text("""SELECT id, name, url, active, last_run_at, last_status, last_rows, revision
                                              FROM cost.cogs_feed WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {"items": [dict(r) for r in rows]}


@router.post("/cogs-feeds", status_code=201)
async def add_feed(
    body: FeedBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    await asyncio.to_thread(
        feed_fetch.check_url, body.url
    )  # refuse private / internal hosts up front

    def make(c):
        return {
            "id": c.execute(
                text("""INSERT INTO cost.cogs_feed (workspace_id, name, url, active, created_by)
                                        VALUES (:ws, :n, :u, :a, :by) RETURNING id"""),
                {
                    "ws": workspace,
                    "n": body.name,
                    "u": body.url,
                    "a": body.active,
                    "by": user["id"],
                },
            ).scalar_one()
        }

    return await _write(
        request,
        workspace,
        user,
        make,
        "cogs_feed.created",
        "cogs_feed",
        workspace,
        after={"name": body.name},
    )


@router.patch("/cogs-feeds/{feed_id}")
async def patch_feed(
    feed_id: UUID,
    body: FeedPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    if body.url:
        await asyncio.to_thread(feed_fetch.check_url, body.url)
    changes = body.model_dump(exclude_unset=True, exclude={"revision"})

    def patch(c):
        sets = ", ".join(f"{k} = :{k}" for k in changes) or "name = name"
        row = c.execute(
            text(f"""UPDATE cost.cogs_feed SET {sets}, revision = revision + 1 WHERE id = :id AND workspace_id = :ws
                                 AND revision = :rev AND deleted_at IS NULL RETURNING revision"""),
            {"id": feed_id, "ws": workspace, "rev": body.revision, **changes},
        ).scalar_one_or_none()
        if row is None:
            raise AppError(
                409, "REVISION_CONFLICT", "The feed changed or was not found; reload and try again."
            )
        return {"id": feed_id, "revision": row}

    return await _write(
        request, workspace, user, patch, "cogs_feed.updated", "cogs_feed", feed_id, after=changes
    )


@router.post("/cogs-feeds/{feed_id}/run")
async def run_feed(
    feed_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    """Fetch now (SSRF-checked) and apply through the same validation as an upload."""
    async with database(request).transaction(workspace) as session:
        feed = (
            (
                await session.execute(
                    text(
                        "SELECT id, url, active FROM cost.cogs_feed WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL"
                    ),
                    {"id": feed_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
    if feed is None:
        raise AppError(404, "NOT_FOUND", "Feed was not found.")
    if not feed["active"]:
        raise AppError(409, "FEED_PAUSED", "Resume the feed before running it.")
    status, result = "ok", None
    try:
        content = await asyncio.to_thread(feed_fetch.fetch, feed["url"])
        result = await _write(
            request,
            workspace,
            user,
            lambda c: costs.run_import(
                c, workspace, user["id"], f"feed-{feed_id}.csv", content, "commit", "feed", feed_id
            ),
            "cogs_feed.applied",
            "cogs_feed",
            feed_id,
        )
    except AppError as exc:
        status = exc.code
    async with database(request).transaction(workspace) as session:
        await session.execute(
            text("""UPDATE cost.cogs_feed SET last_run_at = now(), last_status = :s, last_rows = :r
                                      WHERE id = :id AND workspace_id = :ws"""),
            {"s": status, "r": (result or {}).get("batches"), "id": feed_id, "ws": workspace},
        )
    if result is None:
        raise AppError(422, status, "The feed could not be applied; see its last status.")
    return result


@router.put("/stores/{store_id}/refund-settings")
async def refund_settings(
    store_id: UUID,
    body: RefundSettings,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """CALC-082 booking period and CALC-009 COGS restoration for one store."""

    def put(c):
        row = c.execute(
            text("""UPDATE ws.store SET refund_booking = :b, refunded_cogs_policy = :p, pending_returns_unsellable = :u,
                                updated_at = now(), revision = revision + 1
                                WHERE id = :id AND workspace_id = :ws AND revision = :rev RETURNING revision"""),
            {
                "b": body.refund_booking,
                "p": body.refunded_cogs_policy,
                "u": body.pending_returns_unsellable,
                "id": store_id,
                "ws": workspace,
                "rev": body.revision,
            },
        ).scalar_one_or_none()
        if row is None:
            raise AppError(
                409,
                "REVISION_CONFLICT",
                "The store changed or was not found; reload and try again.",
            )
        return {"id": store_id, "revision": row}

    return await _write(
        request,
        workspace,
        user,
        put,
        "store.refund_settings_updated",
        "store",
        store_id,
        after=body.model_dump(exclude={"revision"}),
    )
