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

from app.costing.service.costs import refresh_bundles_for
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
        await session.run_sync(
            lambda c: refresh_bundles_for(c, workspace, variant_id)
        )  # CALC-005 bundles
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
    if row["source"] == "bundle":
        raise AppError(422, "BUNDLE_BATCH_DERIVED", "Bundle costs come from their components.")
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
        await session.run_sync(
            lambda c: refresh_bundles_for(c, workspace, row["variant_id"])
        )  # CALC-005 bundles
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
        await session.run_sync(
            lambda c: refresh_bundles_for(c, workspace, row["variant_id"])
        )  # CALC-005 bundles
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


# --- expenses (WP-10, SCR-030 indirect / SCR-031 variable; F-D07, F-D08) ------------------
RATE = r"^(0(\.\d{1,6})?|1(\.0{1,6})?)$"  # fraction 0..1 (§3.1 rates)
EXPENSE_COLUMNS = (
    "id, store_id, kind, name, category, amount, currency, frequency, calc_basis, "
    "rate, show_under_advertising, starts_on, ends_on, revision, updated_at"
)
EXPENSE_FIELDS = (
    "store_id",
    "name",
    "category",
    "amount",
    "currency",
    "frequency",
    "calc_basis",
    "rate",
    "show_under_advertising",
    "starts_on",
    "ends_on",
)
FREQUENCIES = ("one_time", "daily", "weekly", "monthly", "monthly_amortized")
BASES = ("pct_of_sales", "per_order", "per_unit", "pct_ad_spend")


class ExpenseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    name: str = Field(min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=60)
    store_id: UUID | None = None
    amount: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    frequency: str | None = None
    calc_basis: str | None = None
    rate: str | None = Field(default=None, pattern=RATE)
    show_under_advertising: bool = False
    starts_on: date
    ends_on: date | None = None


class ExpensePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=60)
    store_id: UUID | None = None
    amount: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    frequency: str | None = None
    calc_basis: str | None = None
    rate: str | None = Field(default=None, pattern=RATE)
    show_under_advertising: bool | None = None
    starts_on: date | None = None
    ends_on: date | None = None


def _check_expense(e: dict) -> None:
    """Mirror of the cost.expense CHECKs with readable 422s."""

    def bad(message):
        raise AppError(422, "VALIDATION_ERROR", message)

    if e["kind"] not in ("indirect", "variable"):
        bad("Kind must be indirect or variable.")
    if (e.get("amount") is None) != (e.get("currency") is None):
        bad("Amount and currency go together.")
    if e.get("ends_on") and e["ends_on"] < e["starts_on"]:
        bad("End date is before the start date.")
    if e["kind"] == "indirect":
        if e.get("frequency") not in FREQUENCIES or e.get("amount") is None:
            bad("Indirect expenses need an amount, currency and frequency.")
        if e.get("calc_basis") or e.get("rate") is not None or e.get("show_under_advertising"):
            bad("Indirect expenses have no basis, rate or advertising flag.")
    else:
        basis = e.get("calc_basis")
        if basis not in BASES or e.get("frequency"):
            bad("Variable expenses need a basis and no frequency.")
        if basis in ("pct_of_sales", "pct_ad_spend") and (
            e.get("rate") is None or e.get("amount") is not None
        ):
            bad("Percentage bases need a rate (fraction 0..1) and no amount.")
        if basis in ("per_order", "per_unit") and (
            e.get("amount") is None or e.get("rate") is not None
        ):
            bad("Per-order and per-unit bases need an amount and currency, no rate.")


def expense_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "kind",
            "name",
            "category",
            "frequency",
            "calc_basis",
            "show_under_advertising",
            "starts_on",
            "ends_on",
            "revision",
            "updated_at",
        )
    }
    out["amount"] = money(row["amount"], row["currency"])
    out["rate"] = (
        None
        if row["rate"] is None
        else format(Decimal(row["rate"]).quantize(Decimal("0.000001")), "f")
    )
    return out


def _values(e: dict) -> dict:
    return {
        **e,
        "amount": None if e.get("amount") is None else Decimal(e["amount"]),
        "rate": None if e.get("rate") is None else Decimal(e["rate"]),
    }


async def _owned_store(session, workspace, store_id):
    if store_id is None:
        return
    owned = (
        await session.execute(
            text("SELECT EXISTS (SELECT 1 FROM ws.store WHERE id=:id AND workspace_id=:ws)"),
            {"id": store_id, "ws": workspace},
        )
    ).scalar_one()
    if not owned:
        raise AppError(404, "NOT_FOUND", "Referenced store was not found.")


@router.get("/expenses")
async def list_expenses(
    request: Request,
    kind: str | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {EXPENSE_COLUMNS} FROM cost.expense
            WHERE workspace_id = :ws AND deleted_at IS NULL
              AND (CAST(:kind AS text) IS NULL OR kind = CAST(:kind AS text))
            ORDER BY kind, starts_on DESC, name"""),
                    {"ws": workspace, "kind": kind},
                )
            )
            .mappings()
            .all()
        )
    return {
        "items": [expense_out(r) for r in rows],
        "frequencies": list(FREQUENCIES),
        "bases": list(BASES),
    }


@router.post("/expenses", status_code=201)
async def create_expense(
    body: ExpenseBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    _check_expense(data)
    async with database(request).transaction(workspace) as session:
        await _owned_store(session, workspace, body.store_id)
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cost.expense(workspace_id, kind, created_by, {", ".join(EXPENSE_FIELDS)})
            VALUES (:ws, :kind, :user, {", ".join(":" + f for f in EXPENSE_FIELDS)})
            RETURNING {EXPENSE_COLUMNS}"""),
                    {**_values(data), "ws": workspace, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="expense.created",
            trace_id=request.state.trace_id,
            entity_type="expense",
            entity_id=str(row["id"]),
            after={k: None if data[k] is None else str(data[k]) for k in ("kind", *EXPENSE_FIELDS)},
        )
    return expense_out(row)


async def _locked_expense(session, workspace, expense_id, revision) -> dict:
    row = (
        (
            await session.execute(
                text(f"""
        SELECT {EXPENSE_COLUMNS} FROM cost.expense
        WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"""),
                {"id": expense_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Expense was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Expense changed. Refresh before trying again.")
    return dict(row)


@router.patch("/expenses/{expense_id}")
async def update_expense(
    expense_id: UUID,
    body: ExpensePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _locked_expense(session, workspace, expense_id, body.revision)
        merged = {**row, **changes}
        merged["amount"] = None if merged.get("amount") is None else str(merged["amount"])
        merged["rate"] = None if merged.get("rate") is None else str(merged["rate"])
        _check_expense(merged)
        await _owned_store(session, workspace, changes.get("store_id"))
        values = _values({k: merged[k] for k in changes})
        assignments = ", ".join(f"{col}=:{col}" for col in changes)
        updated = (
            (
                await session.execute(
                    text(f"""
            UPDATE cost.expense SET {assignments}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {EXPENSE_COLUMNS}"""),
                    {**values, "id": expense_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="expense.updated",
            trace_id=request.state.trace_id,
            entity_type="expense",
            entity_id=str(expense_id),
            before={k: None if row[k] is None else str(row[k]) for k in changes},
            after={k: None if v is None else str(v) for k, v in changes.items()},
        )
    return expense_out(updated)


@router.delete("/expenses/{expense_id}", status_code=204)
async def delete_expense(
    expense_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        row = await _locked_expense(session, workspace, expense_id, revision)
        await session.execute(
            text("""
            UPDATE cost.expense SET deleted_at = now(), revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
            {"id": expense_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="expense.deleted",
            trace_id=request.state.trace_id,
            entity_type="expense",
            entity_id=str(expense_id),
            before={"name": row["name"], "kind": row["kind"]},
        )


# --- fulfilment profiles, payment-fee rules, shipping policy (WP-13 / WP-35) ---------------
PROFILE_COLUMNS = (
    "id, store_id, variant_id, kind, name, currency, cost_per_unit, per_order, per_item, "
    "first_x, first_x_rate, starts_on, ends_on, revision, updated_at"
)
PROFILE_FIELDS = (
    "store_id",
    "variant_id",
    "name",
    "currency",
    "cost_per_unit",
    "per_order",
    "per_item",
    "first_x",
    "first_x_rate",
    "starts_on",
    "ends_on",
)
PROFILE_MONEY = ("cost_per_unit", "per_order", "per_item", "first_x_rate")
RULE_COLUMNS = (
    "id, store_id, payment_method, name, mode, platform_pct, gateway_pct, fixed_fee, "
    "currency, starts_on, ends_on, revision, updated_at"
)
RULE_FIELDS = (
    "store_id",
    "payment_method",
    "name",
    "mode",
    "platform_pct",
    "gateway_pct",
    "fixed_fee",
    "currency",
    "starts_on",
    "ends_on",
)


class ProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    name: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    variant_id: UUID | None = None
    currency: str = Field(pattern=CURRENCY)
    cost_per_unit: str | None = Field(default=None, pattern=AMOUNT)
    per_order: str | None = Field(default=None, pattern=AMOUNT)
    per_item: str | None = Field(default=None, pattern=AMOUNT)
    first_x: int | None = Field(default=None, ge=1, le=10000)
    first_x_rate: str | None = Field(default=None, pattern=AMOUNT)
    starts_on: date
    ends_on: date | None = None


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    cost_per_unit: str | None = Field(default=None, pattern=AMOUNT)
    per_order: str | None = Field(default=None, pattern=AMOUNT)
    per_item: str | None = Field(default=None, pattern=AMOUNT)
    first_x: int | None = Field(default=None, ge=1, le=10000)
    first_x_rate: str | None = Field(default=None, pattern=AMOUNT)
    starts_on: date | None = None
    ends_on: date | None = None


def _check_profile(p: dict) -> None:
    def bad(message):
        raise AppError(422, "VALIDATION_ERROR", message)

    if p["kind"] not in ("shipping", "pick_pack"):
        bad("Kind must be shipping or pick_pack.")
    if p.get("ends_on") and p["ends_on"] < p["starts_on"]:
        bad("End date is before the start date.")
    if p["kind"] == "shipping":
        if p.get("cost_per_unit") is None or any(
            p.get(k) is not None for k in ("per_order", "per_item", "first_x", "first_x_rate")
        ):
            bad("Shipping profiles need a cost per unit only.")
    else:
        if (
            p.get("per_order") is None
            or p.get("per_item") is None
            or p.get("cost_per_unit") is not None
        ):
            bad("Pick & pack profiles need per-order and per-item costs.")
        if p.get("variant_id") is not None:
            bad("Pick & pack profiles apply to whole orders, not one product.")
        if (p.get("first_x") is None) != (p.get("first_x_rate") is None):
            bad("First-X items and their rate go together.")


def profile_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "variant_id",
            "kind",
            "name",
            "first_x",
            "starts_on",
            "ends_on",
            "revision",
            "updated_at",
        )
    }
    out.update({k: money(row[k], row["currency"]) for k in PROFILE_MONEY})
    return out


def _decimals(data: dict, keys) -> dict:
    return {k: (Decimal(v) if k in keys and v is not None else v) for k, v in data.items()}


async def _owned(session, workspace, table: str, row_id):
    if row_id is None:
        return
    owned = (
        await session.execute(
            text(f"SELECT EXISTS (SELECT 1 FROM {table} WHERE id=:id AND workspace_id=:ws)"),
            {"id": row_id, "ws": workspace},
        )
    ).scalar_one()
    if not owned:
        raise AppError(404, "NOT_FOUND", "Referenced record was not found.")


@router.get("/fulfilment-profiles")
async def list_profiles(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {PROFILE_COLUMNS} FROM cost.fulfilment_profile
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY kind, starts_on DESC, name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
        policies = (
            (
                await session.execute(
                    text("""
            SELECT id, name, shipping_policy, revision FROM ws.store
            WHERE workspace_id = :ws AND active ORDER BY name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {"items": [profile_out(r) for r in rows], "stores": [dict(p) for p in policies]}


@router.post("/fulfilment-profiles", status_code=201)
async def create_profile(
    body: ProfileBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    _check_profile(data)
    async with database(request).transaction(workspace) as session:
        await _owned(session, workspace, "ws.store", body.store_id)
        await _owned(session, workspace, "cost.product_variant", body.variant_id)
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cost.fulfilment_profile
              (workspace_id, kind, created_by, {", ".join(PROFILE_FIELDS)})
            VALUES (:ws, :kind, :user, {", ".join(":" + f for f in PROFILE_FIELDS)})
            RETURNING {PROFILE_COLUMNS}"""),
                    {**_decimals(data, PROFILE_MONEY), "ws": workspace, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="fulfilment_profile.created",
            trace_id=request.state.trace_id,
            entity_type="fulfilment_profile",
            entity_id=str(row["id"]),
            after={k: None if v is None else str(v) for k, v in data.items()},
        )
    return profile_out(row)


async def _locked(session, workspace, table: str, columns: str, row_id, revision) -> dict:
    row = (
        (
            await session.execute(
                text(f"""
        SELECT {columns} FROM {table} WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL
        FOR UPDATE"""),
                {"id": row_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Record was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Record changed. Refresh before trying again.")
    return dict(row)


async def _patch(
    session, request, workspace, user, table, columns, row_id, changes, before, action
):
    assignments = ", ".join(f"{col}=:{col}" for col in changes)
    updated = (
        (
            await session.execute(
                text(f"""
        UPDATE {table} SET {assignments}, revision = revision + 1, updated_at = now()
        WHERE id = :id AND workspace_id = :ws RETURNING {columns}"""),
                {**changes, "id": row_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=user["id"],
        action=action,
        trace_id=request.state.trace_id,
        entity_type=table.split(".")[1],
        entity_id=str(row_id),
        before={k: None if before[k] is None else str(before[k]) for k in changes},
        after={k: None if v is None else str(v) for k, v in changes.items()},
    )
    return updated


async def _soft_delete(session, request, workspace, user, table, row_id, action):
    await session.execute(
        text(f"""
        UPDATE {table} SET deleted_at = now(), revision = revision + 1, updated_at = now()
        WHERE id = :id AND workspace_id = :ws"""),
        {"id": row_id, "ws": workspace},
    )
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=user["id"],
        action=action,
        trace_id=request.state.trace_id,
        entity_type=table.split(".")[1],
        entity_id=str(row_id),
    )


@router.patch("/fulfilment-profiles/{profile_id}")
async def update_profile(
    profile_id: UUID,
    body: ProfilePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _locked(
            session,
            workspace,
            "cost.fulfilment_profile",
            PROFILE_COLUMNS,
            profile_id,
            body.revision,
        )
        _check_profile({**row, **changes})
        updated = await _patch(
            session,
            request,
            workspace,
            user,
            "cost.fulfilment_profile",
            PROFILE_COLUMNS,
            profile_id,
            _decimals(changes, PROFILE_MONEY),
            row,
            "fulfilment_profile.updated",
        )
    return profile_out(updated)


@router.delete("/fulfilment-profiles/{profile_id}", status_code=204)
async def delete_profile(
    profile_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        await _locked(
            session, workspace, "cost.fulfilment_profile", PROFILE_COLUMNS, profile_id, revision
        )
        await _soft_delete(
            session,
            request,
            workspace,
            user,
            "cost.fulfilment_profile",
            profile_id,
            "fulfilment_profile.deleted",
        )


class PolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    shipping_policy: str


@router.patch("/stores/{store_id}/shipping-policy")
async def shipping_policy(
    store_id: UUID,
    body: PolicyPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    if body.shipping_policy not in ("sum", "highest"):
        raise AppError(422, "VALIDATION_ERROR", "Shipping policy must be sum or highest.")
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("""
            SELECT id, shipping_policy, revision FROM ws.store WHERE id = :id AND workspace_id = :ws
            FOR UPDATE"""),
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
        updated = (
            (
                await session.execute(
                    text("""
            UPDATE ws.store
            SET shipping_policy = :policy, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING id, name, shipping_policy, revision"""),
                    {"policy": body.shipping_policy, "id": store_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="store.shipping_policy_updated",
            trace_id=request.state.trace_id,
            entity_type="store",
            entity_id=str(store_id),
            before={"shipping_policy": row["shipping_policy"]},
            after={"shipping_policy": body.shipping_policy},
        )
    return dict(updated)


class RuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    payment_method: str = "any"
    mode: str = "rule"
    platform_pct: str = Field(default="0", pattern=RATE)
    gateway_pct: str = Field(default="0", pattern=RATE)
    fixed_fee: str = Field(default="0", pattern=AMOUNT)
    currency: str = Field(pattern=CURRENCY)
    starts_on: date
    ends_on: date | None = None


class RulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    payment_method: str | None = None
    mode: str | None = None
    platform_pct: str | None = Field(default=None, pattern=RATE)
    gateway_pct: str | None = Field(default=None, pattern=RATE)
    fixed_fee: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    starts_on: date | None = None
    ends_on: date | None = None


def _check_rule(r: dict) -> None:
    if r["payment_method"] not in ("any", "prepaid", "cod") or r["mode"] not in ("rule", "auto"):
        raise AppError(422, "VALIDATION_ERROR", "Unknown payment method or mode.")
    if r.get("ends_on") and r["ends_on"] < r["starts_on"]:
        raise AppError(422, "VALIDATION_ERROR", "End date is before the start date.")


def rule_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "payment_method",
            "name",
            "mode",
            "starts_on",
            "ends_on",
            "revision",
            "updated_at",
        )
    }
    out.update(
        {
            k: format(Decimal(row[k]).quantize(Decimal("0.000001")), "f")
            for k in ("platform_pct", "gateway_pct")
        }
    )
    out["fixed_fee"] = money(row["fixed_fee"], row["currency"])
    return out


RULE_DECIMALS = ("platform_pct", "gateway_pct", "fixed_fee")


@router.get("/payment-fee-rules")
async def list_rules(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {RULE_COLUMNS} FROM cost.payment_fee_rule
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY starts_on DESC, name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {"items": [rule_out(r) for r in rows]}


@router.post("/payment-fee-rules", status_code=201)
async def create_rule(
    body: RuleBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    _check_rule(data)
    async with database(request).transaction(workspace) as session:
        await _owned(session, workspace, "ws.store", body.store_id)
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cost.payment_fee_rule(workspace_id, created_by, {", ".join(RULE_FIELDS)})
            VALUES (:ws, :user, {", ".join(":" + f for f in RULE_FIELDS)})
            RETURNING {RULE_COLUMNS}"""),
                    {**_decimals(data, RULE_DECIMALS), "ws": workspace, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="payment_fee_rule.created",
            trace_id=request.state.trace_id,
            entity_type="payment_fee_rule",
            entity_id=str(row["id"]),
            after={k: None if v is None else str(v) for k, v in data.items()},
        )
    return rule_out(row)


@router.patch("/payment-fee-rules/{rule_id}")
async def update_rule(
    rule_id: UUID,
    body: RulePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _locked(
            session, workspace, "cost.payment_fee_rule", RULE_COLUMNS, rule_id, body.revision
        )
        _check_rule({**row, **changes})
        updated = await _patch(
            session,
            request,
            workspace,
            user,
            "cost.payment_fee_rule",
            RULE_COLUMNS,
            rule_id,
            _decimals(changes, RULE_DECIMALS),
            row,
            "payment_fee_rule.updated",
        )
    return rule_out(updated)


@router.delete("/payment-fee-rules/{rule_id}", status_code=204)
async def delete_rule(
    rule_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        await _locked(session, workspace, "cost.payment_fee_rule", RULE_COLUMNS, rule_id, revision)
        await _soft_delete(
            session,
            request,
            workspace,
            user,
            "cost.payment_fee_rule",
            rule_id,
            "payment_fee_rule.deleted",
        )


# --- order inclusion rules and return cost profiles (WP-35, replica M5d) -------------------
RULE_TYPES = ("status", "channel", "tag")
INCLUSION_COLUMNS = (
    "id, store_id, rule_type, value, retain_costs, treat_as_rto, revision, updated_at"
)
RETURN_COLUMNS = (
    "id, store_id, name, currency, return_ship_per_item, proc_per_package, proc_per_item, "
    "starts_on, ends_on, revision, updated_at"
)
RETURN_MONEY = ("return_ship_per_item", "proc_per_package", "proc_per_item")


class InclusionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_type: str
    value: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    retain_costs: bool = True
    treat_as_rto: bool = False


class InclusionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    retain_costs: bool | None = None
    treat_as_rto: bool | None = None


def _check_inclusion(r: dict) -> None:
    if r["rule_type"] not in RULE_TYPES:
        raise AppError(422, "VALIDATION_ERROR", "Rule type must be status, channel or tag.")
    if r["treat_as_rto"] and not r["retain_costs"]:
        raise AppError(422, "VALIDATION_ERROR", "RTO orders always keep their costs (CALC-104).")


def inclusion_out(row) -> dict:
    return {k: row[k] for k in INCLUSION_COLUMNS.split(", ")}


@router.get("/order-inclusion-rules")
async def list_inclusion_rules(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {INCLUSION_COLUMNS} FROM cost.order_inclusion_rule
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY rule_type, value"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
        # What a rule could match: observed statuses, channels and tags (last 365 days).
        seen = (
            (
                await session.execute(
                    text("""
            SELECT array_agg(DISTINCT status) AS statuses,
                   array_agg(DISTINCT coalesce(sales_channel_detail, channel)) AS channels,
                   (SELECT array_agg(DISTINCT t) FROM ledger.order_header o, unnest(o.tags) t
                    WHERE o.workspace_id = :ws AND o.order_ts > now() - interval '365 days') AS tags
            FROM ledger.order_header
            WHERE workspace_id = :ws AND order_ts > now() - interval '365 days'"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .one()
        )
    return {
        "items": [inclusion_out(r) for r in rows],
        "observed": {k: sorted(v or []) for k, v in seen.items()},
    }


@router.post("/order-inclusion-rules", status_code=201)
async def create_inclusion_rule(
    body: InclusionBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    _check_inclusion(data)
    async with database(request).transaction(workspace) as session:
        await _owned(session, workspace, "ws.store", body.store_id)
        duplicate = (
            await session.execute(
                text("""
            SELECT EXISTS (SELECT 1 FROM cost.order_inclusion_rule
              WHERE workspace_id = :ws AND deleted_at IS NULL AND rule_type = :rule_type
                AND value = :value AND store_id IS NOT DISTINCT FROM :store_id)"""),
                {**data, "ws": workspace},
            )
        ).scalar_one()
        if duplicate:
            raise AppError(409, "RULE_EXISTS", "This rule already exists for that store.")
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cost.order_inclusion_rule
              (workspace_id, created_by, store_id, rule_type, value, retain_costs, treat_as_rto)
            VALUES (:ws, :user, :store_id, :rule_type, :value, :retain_costs, :treat_as_rto)
            RETURNING {INCLUSION_COLUMNS}"""),
                    {**data, "ws": workspace, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="order_inclusion_rule.created",
            trace_id=request.state.trace_id,
            entity_type="order_inclusion_rule",
            entity_id=str(row["id"]),
            after={k: None if v is None else str(v) for k, v in data.items()},
        )
    return inclusion_out(row)


@router.patch("/order-inclusion-rules/{rule_id}")
async def update_inclusion_rule(
    rule_id: UUID,
    body: InclusionPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _locked(
            session,
            workspace,
            "cost.order_inclusion_rule",
            INCLUSION_COLUMNS,
            rule_id,
            body.revision,
        )
        _check_inclusion({**row, **changes})
        updated = await _patch(
            session,
            request,
            workspace,
            user,
            "cost.order_inclusion_rule",
            INCLUSION_COLUMNS,
            rule_id,
            changes,
            row,
            "order_inclusion_rule.updated",
        )
    return inclusion_out(updated)


@router.delete("/order-inclusion-rules/{rule_id}", status_code=204)
async def delete_inclusion_rule(
    rule_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        await _locked(
            session, workspace, "cost.order_inclusion_rule", INCLUSION_COLUMNS, rule_id, revision
        )
        await _soft_delete(
            session,
            request,
            workspace,
            user,
            "cost.order_inclusion_rule",
            rule_id,
            "order_inclusion_rule.deleted",
        )


class Surcharge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: str = Field(pattern=r"^[A-Z]{2}$")
    amount: str = Field(pattern=AMOUNT)


class ReturnBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    currency: str = Field(pattern=CURRENCY)
    return_ship_per_item: str = Field(default="0", pattern=AMOUNT)
    proc_per_package: str = Field(default="0", pattern=AMOUNT)
    proc_per_item: str = Field(default="0", pattern=AMOUNT)
    starts_on: date
    ends_on: date | None = None
    surcharges: list[Surcharge] = Field(default_factory=list, max_length=250)


class ReturnPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    return_ship_per_item: str | None = Field(default=None, pattern=AMOUNT)
    proc_per_package: str | None = Field(default=None, pattern=AMOUNT)
    proc_per_item: str | None = Field(default=None, pattern=AMOUNT)
    starts_on: date | None = None
    ends_on: date | None = None


def return_out(row, surcharges: list[dict]) -> dict:
    out = {k: row[k] for k in ("id", "store_id", "name", "starts_on", "ends_on", "revision")}
    out.update({k: money(row[k], row["currency"]) for k in RETURN_MONEY})
    out["surcharges"] = [
        {"country": s["country"], "amount": money(s["amount"], s["currency"])} for s in surcharges
    ]
    return out


async def _surcharges(session, workspace, ids) -> dict:
    rows = (
        (
            await session.execute(
                text("""
        SELECT profile_id, country, amount, currency FROM cost.return_surcharge
        WHERE workspace_id = :ws AND profile_id = ANY(:ids) ORDER BY country"""),
                {"ws": workspace, "ids": list(ids)},
            )
        )
        .mappings()
        .all()
    )
    out: dict = {}
    for r in rows:
        out.setdefault(r["profile_id"], []).append(dict(r))
    return out


def _check_dates(r: dict) -> None:
    if r.get("ends_on") and r["ends_on"] < r["starts_on"]:
        raise AppError(422, "VALIDATION_ERROR", "End date is before the start date.")


@router.get("/return-cost-profiles")
async def list_return_profiles(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {RETURN_COLUMNS} FROM cost.return_cost_profile
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY starts_on DESC, name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
        extra = await _surcharges(session, workspace, [r["id"] for r in rows])
    return {"items": [return_out(r, extra.get(r["id"], [])) for r in rows]}


@router.post("/return-cost-profiles", status_code=201)
async def create_return_profile(
    body: ReturnBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump(exclude={"surcharges"})
    _check_dates(data)
    countries = [s.country for s in body.surcharges]
    if len(set(countries)) != len(countries):
        raise AppError(422, "VALIDATION_ERROR", "Each country may have one surcharge.")
    fields = [k for k in data if k != "surcharges"]
    async with database(request).transaction(workspace) as session:
        await _owned(session, workspace, "ws.store", body.store_id)
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cost.return_cost_profile (workspace_id, created_by, {", ".join(fields)})
            VALUES (:ws, :user, {", ".join(":" + f for f in fields)})
            RETURNING {RETURN_COLUMNS}"""),
                    {**_decimals(data, RETURN_MONEY), "ws": workspace, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        for s in body.surcharges:
            await session.execute(
                text("""
                INSERT INTO cost.return_surcharge
                  (workspace_id, profile_id, country, amount, currency)
                VALUES (:ws, :profile, :country, :amount, :currency)"""),
                {
                    "ws": workspace,
                    "profile": row["id"],
                    "country": s.country,
                    "amount": Decimal(s.amount),
                    "currency": body.currency,
                },
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="return_cost_profile.created",
            trace_id=request.state.trace_id,
            entity_type="return_cost_profile",
            entity_id=str(row["id"]),
            after={
                **{k: None if v is None else str(v) for k, v in data.items()},
                "surcharges": {s.country: s.amount for s in body.surcharges},
            },
        )
        extra = await _surcharges(session, workspace, [row["id"]])
    return return_out(row, extra.get(row["id"], []))


@router.patch("/return-cost-profiles/{profile_id}")
async def update_return_profile(
    profile_id: UUID,
    body: ReturnPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _locked(
            session,
            workspace,
            "cost.return_cost_profile",
            RETURN_COLUMNS,
            profile_id,
            body.revision,
        )
        _check_dates({**row, **changes})
        updated = await _patch(
            session,
            request,
            workspace,
            user,
            "cost.return_cost_profile",
            RETURN_COLUMNS,
            profile_id,
            _decimals(changes, RETURN_MONEY),
            row,
            "return_cost_profile.updated",
        )
        extra = await _surcharges(session, workspace, [profile_id])
    return return_out(updated, extra.get(profile_id, []))


@router.delete("/return-cost-profiles/{profile_id}", status_code=204)
async def delete_return_profile(
    profile_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        await _locked(
            session, workspace, "cost.return_cost_profile", RETURN_COLUMNS, profile_id, revision
        )
        await _soft_delete(
            session,
            request,
            workspace,
            user,
            "cost.return_cost_profile",
            profile_id,
            "return_cost_profile.deleted",
        )
