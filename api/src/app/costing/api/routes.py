"""Costing API (WP-09 products & COGS batches, WP-07 fee taxonomy; replica M5a).

SCR-020 products with COGS coverage, SCR-021 period-method cost batches, SCR-032 fee-code
classification. Reads need costing.read, writes costing.write (CSRF, demo read-only and
grants enforced by require_permission). Writes carry the row revision (409
REVISION_CONFLICT when stale) and append platform.audit_log in the same transaction.
Profit figures are computed on read, so a change applies to the next report request.
ponytail: no closed-period guard yet (ws.period arrives with period close, CALC-024).
"""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.api.deps import database, require_permission, selected_workspace
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

router = APIRouter(tags=["costing"])
READ = require_permission("costing.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"  # NUMERIC(18,4), non-negative unit cost
CURRENCY = r"^[A-Z]{3}$"
PNL_LINES = (
    "payment_fee",
    "marketplace_fee",
    "shipping",
    "refund_admin",
    "tax_withheld",
    "other",
    "unclassified",
)
BATCH_COLUMNS = (
    "id, variant_id, store_id, method, receipt_date, unit_cost, currency, comment, "
    "source, revision, updated_at"
)


def money(amount, currency):
    return (
        None
        if amount is None
        else {
            "amount": format(Decimal(amount).quantize(Decimal("0.0001")), "f"),
            "currency": currency,
        }
    )


def batch_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "variant_id",
            "store_id",
            "method",
            "receipt_date",
            "comment",
            "source",
            "revision",
            "updated_at",
        )
    }
    out["unit_cost"] = money(row["unit_cost"], row["currency"])
    return out


async def workspace_today(session, workspace) -> date:
    tz = (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id=:ws"), {"ws": workspace}
        )
    ).scalar_one()
    return datetime.now(ZoneInfo(tz)).date()


@router.get("/products")
async def products(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        today = await workspace_today(session, workspace)
        rows = (
            (
                await session.execute(
                    text("""
            SELECT p.id, p.internal_sku, p.title, p.tags, p.hidden, p.cogs_method,
                   v.id AS variant_id, v.variant_sku, cb.unit_cost, cb.currency, cb.receipt_date,
                   (SELECT count(*) FROM cost.cost_batch b
                     WHERE b.variant_id = v.id AND b.deleted_at IS NULL) AS batches,
                   coalesce(u.units_sold, 0) AS units_sold, coalesce(u.units_missing,
                     0) AS units_missing
            FROM cost.product p
            JOIN cost.product_variant v ON v.product_id = p.id
            LEFT JOIN LATERAL (
              SELECT b.unit_cost, b.currency, b.receipt_date FROM cost.cost_batch b
              WHERE b.variant_id = v.id AND b.deleted_at IS NULL AND b.store_id IS NULL
                AND b.receipt_date <= :today
              ORDER BY b.receipt_date DESC LIMIT 1) cb ON true
            LEFT JOIN LATERAL (
              SELECT sum(l.qty_ordered) AS units_sold,
                     sum(l.qty_ordered) FILTER (WHERE NOT EXISTS (
                       SELECT 1 FROM cost.cost_batch b
                       WHERE b.variant_id = l.variant_id AND b.deleted_at IS NULL
                         AND (b.store_id IS NULL OR b.store_id = h.store_id)
                         AND b.receipt_date <= (h.order_ts AT TIME ZONE s.timezone)::date
                     )) AS units_missing
              FROM ledger.order_line l
              JOIN ledger.order_header h ON h.id = l.order_id
              JOIN ws.store s ON s.id = h.store_id
              WHERE l.variant_id = v.id) u ON true
            WHERE p.workspace_id = :ws AND p.deleted_at IS NULL AND v.deleted_at IS NULL
            ORDER BY p.title, v.variant_sku"""),
                    {"ws": workspace, "today": today},
                )
            )
            .mappings()
            .all()
        )
    items = []
    for r in rows:
        status = (
            "missing"
            if r["unit_cost"] is None
            else ("partial" if r["units_missing"] else "present")
        )
        items.append(
            {
                "product_id": r["id"],
                "variant_id": r["variant_id"],
                "sku": r["variant_sku"],
                "internal_sku": r["internal_sku"],
                "title": r["title"],
                "tags": r["tags"],
                "hidden": r["hidden"],
                "cogs_method": r["cogs_method"],
                "current_unit_cost": money(r["unit_cost"], r["currency"]),
                "current_since": r["receipt_date"],
                "batches": r["batches"],
                "units_sold": int(r["units_sold"]),
                "units_without_cogs": int(r["units_missing"]),
                "cogs_status": status,
            }
        )
    return {"items": items, "as_of": today}


async def _variant(session, workspace, variant_id: UUID) -> dict:
    row = (
        (
            await session.execute(
                text("""
        SELECT v.id, v.variant_sku, p.title, p.cogs_method FROM cost.product_variant v
        JOIN cost.product p ON p.id = v.product_id
        WHERE v.id = :id AND v.workspace_id = :ws AND v.deleted_at IS NULL"""),
                {"id": variant_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Product variant was not found.")
    return dict(row)


@router.get("/variants/{variant_id}/cost-batches")
async def cost_batches(
    variant_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        variant = await _variant(session, workspace, variant_id)
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {BATCH_COLUMNS} FROM cost.cost_batch
            WHERE variant_id = :id AND workspace_id = :ws AND deleted_at IS NULL
            ORDER BY receipt_date DESC, store_id NULLS FIRST"""),
                    {"id": variant_id, "ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {
        "variant": {
            "id": variant["id"],
            "sku": variant["variant_sku"],
            "title": variant["title"],
            "cogs_method": variant["cogs_method"],
        },
        "items": [batch_out(r) for r in rows],
    }


class BatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt_date: date
    unit_cost: str = Field(pattern=AMOUNT)
    currency: str = Field(pattern=CURRENCY)
    store_id: UUID | None = None
    comment: str | None = Field(default=None, max_length=500)


class BatchPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    receipt_date: date | None = None
    unit_cost: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    comment: str | None = Field(default=None, max_length=500)


async def _ensure_unique(session, workspace, variant_id, store_id, receipt_date, exclude=None):
    clash = (
        await session.execute(
            text("""
        SELECT EXISTS (SELECT 1 FROM cost.cost_batch WHERE workspace_id = :ws AND variant_id = :v
          AND store_id IS NOT DISTINCT FROM :store AND receipt_date = :day AND deleted_at IS NULL
          AND (CAST(:exclude AS uuid) IS NULL OR id <> CAST(:exclude AS uuid)))"""),
            {
                "ws": workspace,
                "v": variant_id,
                "store": store_id,
                "day": receipt_date,
                "exclude": exclude,
            },
        )
    ).scalar_one()
    if clash:
        raise AppError(
            409, "BATCH_EXISTS", "A cost batch already starts on this date for this scope."
        )


@router.post("/variants/{variant_id}/cost-batches", status_code=201)
async def create_batch(
    variant_id: UUID,
    body: BatchBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        variant = await _variant(session, workspace, variant_id)
        if body.store_id is not None:
            owned = (
                await session.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM ws.store WHERE id=:id AND workspace_id=:ws)"
                    ),
                    {"id": body.store_id, "ws": workspace},
                )
            ).scalar_one()
            if not owned:
                raise AppError(404, "NOT_FOUND", "Referenced store was not found.")
        await _ensure_unique(session, workspace, variant_id, body.store_id, body.receipt_date)
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cost.cost_batch(workspace_id, variant_id, store_id, method, receipt_date,
              unit_cost, currency, comment, source)
            VALUES (:ws, :v, :store, :method, :day, :cost, :currency, :comment, 'manual')
            RETURNING {BATCH_COLUMNS}"""),
                    {
                        "ws": workspace,
                        "v": variant_id,
                        "store": body.store_id,
                        "method": variant["cogs_method"],
                        "day": body.receipt_date,
                        "cost": Decimal(body.unit_cost),
                        "currency": body.currency,
                        "comment": body.comment,
                    },
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="cost_batch.created",
            trace_id=request.state.trace_id,
            entity_type="cost_batch",
            entity_id=str(row["id"]),
            after={
                "variant": variant["variant_sku"],
                "receipt_date": str(body.receipt_date),
                "unit_cost": body.unit_cost,
                "currency": body.currency,
            },
        )
    return batch_out(row)


async def _locked_batch(session, workspace, batch_id: UUID, revision: int) -> dict:
    row = (
        (
            await session.execute(
                text(f"""
        SELECT {BATCH_COLUMNS} FROM cost.cost_batch
        WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"""),
                {"id": batch_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Cost batch was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Cost batch changed. Refresh before trying again.")
    return dict(row)


@router.patch("/cost-batches/{batch_id}")
async def update_batch(
    batch_id: UUID,
    body: BatchPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    if "unit_cost" in changes:
        changes["unit_cost"] = Decimal(changes["unit_cost"])
    async with database(request).transaction(workspace) as session:
        row = await _locked_batch(session, workspace, batch_id, body.revision)
        if "receipt_date" in changes:
            await _ensure_unique(
                session,
                workspace,
                row["variant_id"],
                row["store_id"],
                changes["receipt_date"],
                exclude=str(batch_id),
            )
        assignments = ", ".join(f"{col}=:{col}" for col in changes)
        updated = (
            (
                await session.execute(
                    text(f"""
            UPDATE cost.cost_batch SET {assignments}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {BATCH_COLUMNS}"""),
                    {**changes, "id": batch_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="cost_batch.updated",
            trace_id=request.state.trace_id,
            entity_type="cost_batch",
            entity_id=str(batch_id),
            before={k: str(row[k]) for k in changes},
            after={k: str(v) for k, v in changes.items()},
        )
    return batch_out(updated)


@router.delete("/cost-batches/{batch_id}", status_code=204)
async def delete_batch(
    batch_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Soft delete (deleted_at); rows are never removed."""
    async with database(request).transaction(workspace) as session:
        row = await _locked_batch(session, workspace, batch_id, revision)
        await session.execute(
            text("""
            UPDATE cost.cost_batch SET deleted_at = now(), revision = revision + 1,
              updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
            {"id": batch_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="cost_batch.deleted",
            trace_id=request.state.trace_id,
            entity_type="cost_batch",
            entity_id=str(batch_id),
            before={
                "receipt_date": str(row["receipt_date"]),
                "unit_cost": str(row["unit_cost"]),
                "currency": row["currency"],
            },
        )


@router.get("/fee-taxonomy")
async def fee_taxonomy(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        timezone = (
            await session.execute(
                text("SELECT timezone FROM ws.workspace WHERE id=:ws"), {"ws": workspace}
            )
        ).scalar_one()
        rows = (
            (
                await session.execute(
                    text("""
            SELECT t.id, t.channel, t.fee_code, t.pnl_line, t.revision, t.first_seen_at,
                   t.classified_at, f.currency, count(f.id) AS events, sum(f.amount) AS amount,
                   max(f.posted_ts) AS last_posted
            FROM ledger.fee_taxonomy t
            LEFT JOIN ledger.fee_event f ON f.taxonomy_id = t.id AND f.workspace_id = t.workspace_id
            WHERE t.workspace_id = :ws
            GROUP BY t.id, f.currency ORDER BY t.pnl_line = 'unclassified' DESC, t.fee_code"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    items: dict = {}
    for r in rows:
        item = items.setdefault(
            r["id"],
            {
                "id": r["id"],
                "channel": r["channel"],
                "fee_code": r["fee_code"],
                "pnl_line": r["pnl_line"],
                "revision": r["revision"],
                "first_seen_at": r["first_seen_at"],
                "classified_at": r["classified_at"],
                "events": 0,
                "totals": [],
                "last_posted": None,
            },
        )
        item["events"] += int(r["events"])
        if r["currency"]:
            item["totals"].append(money(r["amount"], r["currency"]))
            item["last_posted"] = max(filter(None, [item["last_posted"], r["last_posted"]]))
    return {"items": list(items.values()), "pnl_lines": list(PNL_LINES), "timezone": timezone}


class TaxonomyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    pnl_line: str


@router.patch("/fee-taxonomy/{taxonomy_id}")
async def classify_fee(
    taxonomy_id: UUID,
    body: TaxonomyPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    if body.pnl_line not in PNL_LINES:
        raise AppError(422, "VALIDATION_ERROR", "Unknown P&L line.")
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("""
            SELECT id, fee_code, pnl_line, revision FROM ledger.fee_taxonomy
            WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                    {"id": taxonomy_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AppError(404, "NOT_FOUND", "Fee code was not found.")
        if row["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Fee code changed. Refresh before trying again."
            )
        updated = (
            (
                await session.execute(
                    text("""
            UPDATE ledger.fee_taxonomy SET pnl_line = :line, classified_at = now(),
              classified_by = :user, revision = revision + 1
            WHERE id = :id AND workspace_id = :ws
            RETURNING id, channel, fee_code, pnl_line, revision, classified_at"""),
                    {"line": body.pnl_line, "user": user["id"], "id": taxonomy_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="fee_taxonomy.classified",
            trace_id=request.state.trace_id,
            entity_type="fee_taxonomy",
            entity_id=str(taxonomy_id),
            before={"pnl_line": row["pnl_line"]},
            after={"pnl_line": body.pnl_line},
        )
    return dict(updated)
