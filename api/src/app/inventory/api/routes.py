"""Inventory API (WP-15; SCR-060..064, SCR-137). Reads need profit.read, changes
inventory.write (CSRF, demo read-only, audit, revisions). Units are integers; money is
4-dp strings with currency. Read only toward providers: nothing is sent to a supplier,
3PL or marketplace."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.costing.service.batches import create_po_batch
from app.errors import AppError
from app.inventory.domain import planner as calc
from app.inventory.repo import read
from app.inventory.service import planner as service
from app.platform.audit import append_audit
from app.profit.api.routes import Filters  # shared report filter parameters
from app.profit.service import report
from app.workspace.api.deps import database, require_permission, selected_workspace

router = APIRouter(prefix="/inventory", tags=["inventory"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("inventory.write", product="*", market="*")
Q4 = Decimal("0.0001")
AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"
MONEY_KEYS = (
    "unit_cost",
    "price",
    "profit_per_unit",
    "stock_value",
    "potential_sales",
    "potential_profit",
    "funds_needed",
    "sales_at_risk",
    "profit_at_risk",
    "missed_profit",
    "profit_forecast_30",
)
NUMBER_KEYS = ("velocity", "days_of_cover", "days_until_next_order")
EXISTS_VARIANT = """SELECT EXISTS (SELECT 1 FROM cost.product_variant
                    WHERE id = :v AND workspace_id = :ws)"""


def money(v, currency):
    if v is None:
        return None
    amount = format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
    return {"amount": amount, "currency": currency}


def num(v):
    return None if v is None else format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")


async def _run(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return await session.run_sync(fn)


def _scope(conn, workspace, user, f: Filters):
    return report.context(conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency)


@router.get("/planner")
async def inventory_planner(
    request: Request,
    f: Annotated[Filters, Depends()],
    warehouse: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-060: stock, pipeline, weighted velocity, cover, next order, reorder and money."""

    def build(conn):
        stores, currency, today = _scope(conn, workspace, user, f)
        rows, whs = service.planner(conn, workspace, stores, currency, today, warehouse)
        items = []
        for r in rows:
            out = {k: v for k, v in r.items() if k not in MONEY_KEYS + NUMBER_KEYS}
            out.update({k: money(r[k], currency) for k in MONEY_KEYS})
            out.update({k: num(r[k]) for k in NUMBER_KEYS})
            items.append(out)

        def total(k):
            return sum((r[k] for r in rows if r[k] is not None), Decimal(0))

        return {
            "currency": currency,
            "as_of": today,
            "warehouses": [
                {k: w[k] for k in ("id", "code", "name", "kind", "locations")} for w in whs
            ],
            "items": items,
            "totals": {
                "stock_value": money(total("stock_value"), currency),
                "funds_needed": money(total("funds_needed"), currency),
                "missed_profit": money(total("missed_profit"), currency),
                "reorder_now": sum(1 for r in rows if r["status"] == "REORDER_NOW"),
                "unknown_value": sum(1 for r in rows if r["stock_value"] is None),
            },
        }

    return await _run(request, workspace, build)


@router.get("/history")
async def stock_history(
    request: Request,
    f: Annotated[Filters, Depends()],
    warehouse: str = "",
    variant: str = "",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-064: reconciliation per warehouse and product over the period (CALC-040) and the
    daily stock series of one warehouse / product when both are given."""

    def build(conn):
        stores, _, today = _scope(conn, workspace, user, f)
        first = report.first_day(conn, workspace, stores)
        start, end = report.resolve_period(f.period, today, first, f.start, f.end)
        whs = service.visible_warehouses(conn, workspace, stores, warehouse)
        rows = service.reconciliation(conn, workspace, whs, start, end)
        series = []
        if warehouse and variant and whs:
            series = read.snapshots(conn, workspace, whs[0]["id"], variant, start, end)
        return {
            "from": start,
            "to": end,
            "items": rows,
            "series": series,
            "warehouses": [{"id": w["id"], "code": w["code"], "name": w["name"]} for w in whs],
        }

    return await _run(request, workspace, build)


@router.get("/warehouses")
async def warehouses(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    def build(conn):
        keys = ("id", "code", "name", "kind", "stores", "locations")
        return {"items": [{k: w[k] for k in keys} for w in read.warehouses(conn, workspace)]}

    return await _run(request, workspace, build)


# --- product planning settings (SCR-137) -----------------------------------------------------
class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int | None = None  # None = first save
    supplier_id: UUID | None = None
    mfg_days: int = Field(default=30, ge=0, le=365)
    ship_days: int = Field(default=10, ge=0, le=365)
    buffer_days: int = Field(default=5, ge=0, le=365)
    target_days: int = Field(default=60, ge=0, le=730)
    safety_stock: int = Field(default=0, ge=0, le=10**7)
    growth_pct: str = Field(default="0", pattern=r"^-?\d{1,2}(\.\d{1,6})?$")
    season: str = Field(default="1", pattern=r"^\d{1,2}(\.\d{1,6})?$")
    weights: list[str] = Field(
        default_factory=lambda: ["0.15", "0.15", "0.30", "0.25", "0.15"], min_length=5, max_length=5
    )
    moq: int | None = Field(default=None, ge=1, le=10**7)
    carton: int | None = Field(default=None, ge=1, le=10**6)
    pipeline_basis: bool = False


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
SETTING_PLAIN = (
    "variant_id",
    "supplier_id",
    "mfg_days",
    "ship_days",
    "buffer_days",
    "target_days",
    "safety_stock",
    "moq",
    "carton",
    "pipeline_basis",
    "revision",
)


def setting_out(row) -> dict:
    out = {k: row[k] for k in SETTING_PLAIN}
    out.update(
        growth_pct=num(row["growth_pct"]),
        season=num(row["season"]),
        weights=[num(w) for w in row["weights"]],
    )
    return out


@router.get("/products/{variant_id}/settings")
async def get_settings(
    variant_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        known = (
            await session.execute(text(EXISTS_VARIANT), {"ws": workspace, "v": variant_id})
        ).scalar_one()
        row = (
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
    if not known:
        raise AppError(404, "NOT_FOUND", "Product was not found.")
    if row:
        return setting_out(row)
    defaults = SettingsBody().model_dump()
    return {**defaults, "variant_id": variant_id, "revision": None}


@router.put("/products/{variant_id}/settings")
async def put_settings(
    variant_id: UUID,
    body: SettingsBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    weights = [Decimal(w) for w in body.weights]
    if any(w < 0 for w in weights) or sum(weights) != 1:
        raise AppError(422, "VALIDATION_ERROR", "Velocity weights must be >= 0 and add up to 1.")
    data = body.model_dump(exclude={"revision"})
    data.update(growth_pct=Decimal(body.growth_pct), season=Decimal(body.season), weights=weights)
    if data["season"] <= 0:
        raise AppError(422, "VALIDATION_ERROR", "Seasonality must be above zero.")
    async with database(request).transaction(workspace) as session:
        known = (
            await session.execute(text(EXISTS_VARIANT), {"ws": workspace, "v": variant_id})
        ).scalar_one()
        if not known:
            raise AppError(404, "NOT_FOUND", "Product was not found.")
        if body.supplier_id:
            supplier = (
                await session.execute(
                    text("""SELECT EXISTS (SELECT 1 FROM inv.supplier WHERE id = :s
                            AND workspace_id = :ws AND deleted_at IS NULL)"""),
                    {"ws": workspace, "s": body.supplier_id},
                )
            ).scalar_one()
            if not supplier:
                raise AppError(404, "NOT_FOUND", "Supplier was not found.")
        current = (
            await session.execute(
                text("""SELECT revision FROM inv.product_setting
                        WHERE workspace_id = :ws AND variant_id = :v FOR UPDATE"""),
                {"ws": workspace, "v": variant_id},
            )
        ).scalar_one_or_none()
        if current != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Settings changed. Refresh before trying again."
            )
        cols = ", ".join(SETTING_FIELDS)
        vals = ", ".join(":" + k for k in SETTING_FIELDS)
        sets = ", ".join(f"{k} = EXCLUDED.{k}" for k in SETTING_FIELDS)
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO inv.product_setting (workspace_id, variant_id, updated_by, {cols})
            VALUES (:ws, :v, :user, {vals})
            ON CONFLICT (workspace_id, variant_id) DO UPDATE SET {sets},
              updated_by = EXCLUDED.updated_by, updated_at = now(),
              revision = inv.product_setting.revision + 1
            RETURNING *"""),
                    {**data, "ws": workspace, "v": variant_id, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="inventory.product_settings_saved",
            trace_id=request.state.trace_id,
            entity_type="product_setting",
            entity_id=str(variant_id),
            after={k: str(v) for k, v in data.items()},
        )
    return setting_out(row)


# --- suppliers (SCR-062) ---------------------------------------------------------------------
class SupplierBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    mfg_days: int = Field(default=0, ge=0, le=365)
    ship_days: int = Field(default=0, ge=0, le=365)
    payment_terms: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)


class SupplierPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    mfg_days: int | None = Field(default=None, ge=0, le=365)
    ship_days: int | None = Field(default=None, ge=0, le=365)
    payment_terms: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)


SUPPLIER = "id, name, currency, mfg_days, ship_days, payment_terms, notes, revision"


@router.get("/suppliers")
async def list_suppliers(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {SUPPLIER},
              (SELECT count(*) FROM inv.purchase_order o WHERE o.supplier_id = s.id
                 AND o.status IN ('ordered', 'shipped', 'received')) AS open_orders
            FROM inv.supplier s WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY name"""),
                    {"ws": workspace},
                )
            )
            .mappings()
            .all()
        )
    return {"items": [dict(r) for r in rows]}


@router.post("/suppliers", status_code=201)
async def create_supplier(
    body: SupplierBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO inv.supplier (workspace_id, created_by, name, currency, mfg_days,
              ship_days, payment_terms, notes)
            VALUES (:ws, :user, :name, :currency, :mfg_days, :ship_days, :payment_terms, :notes)
            RETURNING {SUPPLIER}"""),
                    {**body.model_dump(), "ws": workspace, "user": user["id"]},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="inventory.supplier_created",
            trace_id=request.state.trace_id,
            entity_type="supplier",
            entity_id=str(row["id"]),
            after=body.model_dump(),
        )
    return dict(row)


@router.patch("/suppliers/{supplier_id}")
async def update_supplier(
    supplier_id: UUID,
    body: SupplierPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        before = (
            (
                await session.execute(
                    text(f"""SELECT {SUPPLIER} FROM inv.supplier
                         WHERE id = :id AND workspace_id = :ws
                         AND deleted_at IS NULL FOR UPDATE"""),
                    {"id": supplier_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if before is None:
            raise AppError(404, "NOT_FOUND", "Supplier was not found.")
        if before["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Supplier changed. Refresh before trying again."
            )
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        row = (
            (
                await session.execute(
                    text(f"""
            UPDATE inv.supplier SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {SUPPLIER}"""),
                    {**changes, "id": supplier_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="inventory.supplier_updated",
            trace_id=request.state.trace_id,
            entity_type="supplier",
            entity_id=str(supplier_id),
            before={k: before[k] for k in changes},
            after=changes,
        )
    return dict(row)


# --- purchase orders (SCR-061) and inbound shipments (SCR-063) -------------------------------
class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    variant_id: UUID
    qty: int = Field(ge=1, le=10**7)
    unit_price: str = Field(pattern=AMOUNT)


class OrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str | None = Field(default=None, min_length=1, max_length=40)
    supplier_id: UUID
    warehouse_id: UUID
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    freight: str = Field(default="0", pattern=AMOUNT)
    expected_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    lines: list[Line] = Field(min_length=1, max_length=200)


class OrderPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    status: Literal["ordered", "shipped", "cancelled"] | None = None
    freight: str | None = Field(default=None, pattern=AMOUNT)
    expected_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_id: UUID
    qty: int = Field(ge=1, le=10**7)


class ReceiveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    lines: list[Receipt] = Field(min_length=1, max_length=200)


class CloseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


ORDER = (
    "o.id, o.number, o.supplier_id, s.name AS supplier, o.warehouse_id, w.code AS warehouse, "
    "o.status, o.currency, o.freight, o.ordered_on, o.expected_on, o.shipped_on, o.closed_on, "
    "o.notes, o.revision"
)
TRANSITIONS = {"ordered": {"draft"}, "shipped": {"ordered"}, "cancelled": {"draft", "ordered"}}


async def _order(session, workspace, order_id) -> dict:
    row = (
        (
            await session.execute(
                text(f"""
        SELECT {ORDER} FROM inv.purchase_order o JOIN inv.supplier s ON s.id = o.supplier_id
        JOIN inv.warehouse w ON w.id = o.warehouse_id
        WHERE o.id = :id AND o.workspace_id = :ws"""),
                {"id": order_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Purchase order was not found.")
    lines = (
        (
            await session.execute(
                text("""
        SELECT l.id, l.variant_id, v.variant_sku AS sku, p.title, l.qty, l.unit_price,
               l.shipped_qty, l.received_qty, l.cost_batch_id
        FROM inv.purchase_order_line l JOIN cost.product_variant v ON v.id = l.variant_id
        JOIN cost.product p ON p.id = v.product_id
        WHERE l.purchase_order_id = :id AND l.workspace_id = :ws ORDER BY v.variant_sku"""),
                {"id": order_id, "ws": workspace},
            )
        )
        .mappings()
        .all()
    )
    return {**dict(row), "lines": [dict(x) for x in lines]}


def order_out(o: dict) -> dict:
    cur, done = o["currency"], o["status"] in ("received", "closed")
    shipped = sum(x["shipped_qty"] for x in o["lines"])
    received = sum(x["received_qty"] for x in o["lines"])
    out = {k: v for k, v in o.items() if k not in ("freight", "lines")}
    out["freight"] = money(o["freight"], cur)
    out["lines"] = [
        {
            **{k: v for k, v in x.items() if k != "unit_price"},
            "unit_price": money(x["unit_price"], cur),
            "discrepancy": x["received_qty"] - x["shipped_qty"] if done else None,
        }
        for x in o["lines"]
    ]
    value = sum((Decimal(x["unit_price"]) * x["qty"] for x in o["lines"]), Decimal(0))
    out["value"] = money(value, cur)
    out["units"] = sum(x["qty"] for x in o["lines"])
    out["shipped_units"], out["received_units"] = shipped, received
    out["pct_received"] = num(Decimal(received) / shipped) if shipped else None
    return out


async def _orders(session, workspace, where: str, params: dict) -> list[dict]:
    ids = (
        (
            await session.execute(
                text(f"SELECT id FROM inv.purchase_order WHERE workspace_id = :ws {where}"),
                {"ws": workspace, **params},
            )
        )
        .scalars()
        .all()
    )
    return [order_out(await _order(session, workspace, i)) for i in ids]


@router.get("/purchase-orders")
async def list_orders(
    request: Request, status: str = "", workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        items = await _orders(
            session,
            workspace,
            "AND (:status = '' OR status = :status) ORDER BY created_at DESC LIMIT 200",
            {"status": status},
        )
    return {"items": items}


@router.get("/shipments")
async def inbound(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    """SCR-063: purchase orders on the way or being received, with % received and line
    discrepancies once receiving is complete."""
    async with database(request).transaction(workspace) as session:
        items = await _orders(
            session,
            workspace,
            "AND status IN ('shipped', 'received') ORDER BY expected_on NULLS LAST",
            {},
        )
    return {"items": items}


async def _today(session, workspace) -> date:
    """The workspace's local business day: purchase-order and receipt dates are local days."""
    tz = (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()
    return report.today_in(tz)


async def _audit(session, request, workspace, user, action, order_id, **kw):
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=user["id"],
        action=action,
        trace_id=request.state.trace_id,
        entity_type="purchase_order",
        entity_id=str(order_id),
        **kw,
    )


@router.post("/purchase-orders", status_code=201)
async def create_order(
    body: OrderBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    variants = [x.variant_id for x in body.lines]
    if len(set(variants)) != len(variants):
        raise AppError(422, "VALIDATION_ERROR", "Each product may appear once per order.")
    async with database(request).transaction(workspace) as session:
        found = (
            await session.execute(
                text("""
            SELECT (SELECT count(*) FROM inv.supplier WHERE id = :s AND workspace_id = :ws
                      AND deleted_at IS NULL)
                 + (SELECT count(*) FROM inv.warehouse WHERE id = :w AND workspace_id = :ws)
                 + (SELECT count(*) FROM cost.product_variant WHERE workspace_id = :ws
                      AND id = ANY(:vs))"""),
                {"s": body.supplier_id, "w": body.warehouse_id, "ws": workspace, "vs": variants},
            )
        ).scalar_one()
        if found != 2 + len(variants):
            raise AppError(404, "NOT_FOUND", "Supplier, warehouse or product was not found.")
        number = body.number
        if not number:
            n = (
                await session.execute(
                    text("SELECT count(*) + 1 FROM inv.purchase_order WHERE workspace_id = :ws"),
                    {"ws": workspace},
                )
            ).scalar_one()
            number = f"PO-{await _today(session, workspace):%Y%m%d}-{n:03d}"
        taken = (
            await session.execute(
                text("""SELECT EXISTS (SELECT 1 FROM inv.purchase_order
                        WHERE workspace_id = :ws AND number = :n)"""),
                {"ws": workspace, "n": number},
            )
        ).scalar_one()
        if taken:
            raise AppError(409, "PO_NUMBER_EXISTS", "A purchase order with this number exists.")
        po = (
            await session.execute(
                text("""
            INSERT INTO inv.purchase_order (workspace_id, number, supplier_id, warehouse_id,
              currency, freight, expected_on, notes, created_by)
            VALUES (:ws, :n, :s, :w, :c, :f, :e, :notes, :user) RETURNING id"""),
                {
                    "ws": workspace,
                    "n": number,
                    "s": body.supplier_id,
                    "w": body.warehouse_id,
                    "c": body.currency,
                    "f": Decimal(body.freight),
                    "e": body.expected_on,
                    "notes": body.notes,
                    "user": user["id"],
                },
            )
        ).scalar_one()
        for x in body.lines:
            await session.execute(
                text("""
                INSERT INTO inv.purchase_order_line (workspace_id, purchase_order_id, variant_id,
                  qty, unit_price) VALUES (:ws, :po, :v, :q, :p)"""),
                {
                    "ws": workspace,
                    "po": po,
                    "v": x.variant_id,
                    "q": x.qty,
                    "p": Decimal(x.unit_price),
                },
            )
        await _audit(
            session,
            request,
            workspace,
            user,
            "inventory.purchase_order_created",
            po,
            after={"number": number, "lines": len(body.lines)},
        )
        return order_out(await _order(session, workspace, po))


async def _lock_order(session, workspace, order_id, revision):
    row = (
        (
            await session.execute(
                text("""
        SELECT id, status, revision, currency, freight, number, warehouse_id
        FROM inv.purchase_order WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                {"id": order_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Purchase order was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Purchase order changed. Refresh first.")
    return row


@router.patch("/purchase-orders/{order_id}")
async def update_order(
    order_id: UUID,
    body: OrderPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        po = await _lock_order(session, workspace, order_id, body.revision)
        if po["status"] in ("closed", "cancelled"):
            raise AppError(422, "PO_LOCKED", "Closed or cancelled orders cannot change.")
        status = changes.get("status")
        if status and po["status"] not in TRANSITIONS[status]:
            raise AppError(
                422, "PO_TRANSITION", f"An order in {po['status']} cannot become {status}."
            )
        if "freight" in changes:
            changes["freight"] = Decimal(changes["freight"])
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        stamp = {"ordered": ", ordered_on = :today", "shipped": ", shipped_on = :today"}
        await session.execute(
            text(f"""
            UPDATE inv.purchase_order SET {sets}{stamp.get(status, "")}, revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
            {**changes, "id": order_id, "ws": workspace, "today": await _today(session, workspace)},
        )
        if status == "shipped":  # everything ordered is on the way unless receiving differs
            await session.execute(
                text("""UPDATE inv.purchase_order_line SET shipped_qty = qty
                        WHERE purchase_order_id = :id AND workspace_id = :ws"""),
                {"id": order_id, "ws": workspace},
            )
        await _audit(
            session,
            request,
            workspace,
            user,
            "inventory.purchase_order_updated",
            order_id,
            before={"status": po["status"]},
            after={k: str(v) for k, v in changes.items()},
        )
        return order_out(await _order(session, workspace, order_id))


@router.post("/purchase-orders/{order_id}/receive")
async def receive(
    order_id: UUID,
    body: ReceiveBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Record received units per line (partial receipts allowed; over-receipt shows as a
    discrepancy) and a 'received' stock movement for reconciliation (CALC-040)."""
    async with database(request).transaction(workspace) as session:
        po = await _lock_order(session, workspace, order_id, body.revision)
        if po["status"] not in ("shipped", "received"):
            raise AppError(422, "PO_TRANSITION", "Only shipped orders can be received.")
        lines = {x["id"]: x for x in (await _order(session, workspace, order_id))["lines"]}
        today = await _today(session, workspace)
        for r in body.lines:
            line = lines.get(r.line_id)
            if line is None:
                raise AppError(404, "NOT_FOUND", "Order line was not found.")
            await session.execute(
                text("""UPDATE inv.purchase_order_line SET received_qty = received_qty + :q
                        WHERE id = :id AND workspace_id = :ws"""),
                {"q": r.qty, "id": r.line_id, "ws": workspace},
            )
            await session.execute(
                text("""
                INSERT INTO inv.stock_movement (workspace_id, warehouse_id, variant_id, day, kind,
                  qty, reference, po_line_id, created_by)
                VALUES (:ws, :wh, :v, :today, 'received', :q, :ref, :line, :user)"""),
                {
                    "ws": workspace,
                    "wh": po["warehouse_id"],
                    "today": today,
                    "v": line["variant_id"],
                    "q": r.qty,
                    "ref": po["number"],
                    "line": r.line_id,
                    "user": user["id"],
                },
            )
        done = (
            await session.execute(
                text("""SELECT bool_and(received_qty >= shipped_qty) FROM inv.purchase_order_line
                        WHERE purchase_order_id = :id AND workspace_id = :ws"""),
                {"id": order_id, "ws": workspace},
            )
        ).scalar_one()
        await session.execute(
            text("""UPDATE inv.purchase_order SET status = :s, revision = revision + 1,
                    updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
            {"s": "received" if done else "shipped", "id": order_id, "ws": workspace},
        )
        await _audit(
            session,
            request,
            workspace,
            user,
            "inventory.purchase_order_received",
            order_id,
            after={str(r.line_id): r.qty for r in body.lines},
        )
        return order_out(await _order(session, workspace, order_id))


@router.post("/purchase-orders/{order_id}/close")
async def close(
    order_id: UUID,
    body: CloseBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """F-C11 / CALC-086: freight is allocated over received units into a landed unit cost and
    each received line becomes a period-method COGS batch dated today."""
    async with database(request).transaction(workspace) as session:
        po = await _lock_order(session, workspace, order_id, body.revision)
        if po["status"] not in ("shipped", "received"):
            raise AppError(422, "PO_TRANSITION", "Only shipped or received orders can be closed.")
        lines = [
            x
            for x in (await _order(session, workspace, order_id))["lines"]
            if x["received_qty"] > 0
        ]
        if not lines:
            raise AppError(422, "PO_NOTHING_RECEIVED", "Receive at least one unit before closing.")
        today = await _today(session, workspace)
        landed = calc.landed_costs(
            [x["received_qty"] for x in lines],
            [Decimal(x["unit_price"]) for x in lines],
            Decimal(po["freight"]),
        )
        for x, unit in zip(lines, landed, strict=True):
            batch = await create_po_batch(
                session,
                workspace,
                x["variant_id"],
                today,
                unit,
                po["currency"],
                x["received_qty"],
                order_id,
                f"{po['number']} landed cost",
            )
            await session.execute(
                text("""UPDATE inv.purchase_order_line SET cost_batch_id = :b
                        WHERE id = :id AND workspace_id = :ws"""),
                {"b": batch, "id": x["id"], "ws": workspace},
            )
        await session.execute(
            text("""UPDATE inv.purchase_order SET status = 'closed', closed_on = :today,
                    revision = revision + 1, updated_at = now()
                    WHERE id = :id AND workspace_id = :ws"""),
            {"id": order_id, "ws": workspace, "today": today},
        )
        await _audit(
            session,
            request,
            workspace,
            user,
            "inventory.purchase_order_closed",
            order_id,
            after={"batches": len(lines)},
        )
        return order_out(await _order(session, workspace, order_id))
