"""Profit reporting service: ledger aggregates -> converted cells -> tiles / P&L / products.

FX (CALC-026): every amount is converted at the rate dated on its store-local day (order /
posted date policy) with workspace manual rates first (direct, inverse, or through one
pivot currency). The rate ids used are returned as lineage. A missing rate flags
FX_MISSING and the money is reported as null, never as zero.
"""

from collections import defaultdict
from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from app.profit.domain import calcs, pnl
from app.profit.domain.pnl import Components
from app.profit.repo import b2b as b2b_read
from app.profit.repo import read
from app.profit.service.book import Lookups, add_b2b, add_expenses, build_book
from app.profit.service.cells import (
    ALLOCATION_QUANTUM,
    ZERO,
    Book,
    Cell,
    detail_of,
    region_key,
    total,
)
from app.profit.service.fulfilment import (
    add_courier_unallocated,
    add_fulfilment,
    add_returns,
    courier_actuals,
)
from app.profit.service.fx import Fx
from app.profit.service.periods import (
    by_period,
    compare_range,
    month_start,
    period_key,
    resolve_period,
    shift_month,
    tiles,
    today_in,
)

# The book is built in book.py / fulfilment.py, periods live in periods.py; other contexts keep
# importing them from here (`report.build_book`, `report.today_in`, ...). context() looks
# today_in up in this module, so tests can monkeypatch `report.today_in`.
__all__ = [
    "ALLOCATION_QUANTUM",
    "ZERO",
    "Book",
    "Cell",
    "Fx",
    "Lookups",
    "ZoneInfo",
    "add_b2b",
    "add_courier_unallocated",
    "add_expenses",
    "add_fulfilment",
    "add_returns",
    "build_book",
    "by_period",
    "compare_range",
    "context",
    "courier_actuals",
    "detail_of",
    "first_day",
    "fx_table",
    "group_key",
    "month_start",
    "order_headers",
    "period_key",
    "products",
    "region_key",
    "resolve_period",
    "scope_stores",
    "shift_month",
    "tiles",
    "today_in",
    "total",
]


def context(conn, workspace, user_id, entity: str, channel: str, store: str, currency: str):
    """Visible stores after the entity / channel / store filter, the reporting currency and
    today in the store (one store) or workspace timezone."""
    settings = read.workspace_settings(conn, workspace)
    stores = scope_stores(read.visible_stores(conn, workspace, user_id), entity, channel, store)
    tz = stores[0]["timezone"] if len(stores) == 1 else settings["timezone"]
    return stores, currency or settings["reporting_currency"], today_in(tz)


def order_headers(conn, workspace, order_ids: list) -> dict:
    """Display facts for orders (reference, local time, store, destination) for other contexts."""
    return read.order_headers(conn, workspace, order_ids)


def fx_table(conn, workspace) -> "Fx":
    """Manual-rate converter (CALC-026) for other contexts: fx.rate(base, quote, day)."""
    return Fx(read.rates(conn, workspace))


def first_day(conn, workspace, stores: list[dict]) -> date | None:
    """Earliest sale in scope: ledger orders or posted B2B documents."""
    if not stores:
        return None
    ids = [s["id"] for s in stores]
    days = [read.first_order_day(conn, workspace, ids), b2b_read.first_day(conn, workspace, ids)]
    return min((d for d in days if d is not None), default=None)


def scope_stores(stores: list[dict], entity: str, channel: str, store: str) -> list[dict]:
    """Filtered stores; each carries group_view (consolidated entity view: intercompany B2B
    sales are eliminated, CALC-101)."""
    group = entity in ("", "consolidated")
    return [
        s | {"group_view": group}
        for s in stores
        if (entity in ("", "consolidated") or str(s["legal_entity_id"]) == entity)
        and (not channel or s["channel"] == channel)
        and (not store or str(s["id"]) == store)
    ]


def group_key(cell: Cell, group_by: str):
    if group_by in ("region", "order"):
        return cell.detail, None
    if group_by == "store":
        return str(cell.store["id"]), cell.store["name"]
    if group_by == "entity":
        return str(cell.store["legal_entity_id"]), cell.store["entity_name"] or "Unassigned"
    if group_by == "channel":
        return cell.store["channel"], cell.store["channel"]
    return (str(cell.variant) if cell.variant else "unmapped"), None


def products(book: Book, group_by: str) -> list[dict]:
    """Product (or store / entity / channel) rows. Store-level payment fees and ad spend are
    allocated to the store's rows by compat Sales share (CALC-023, conservation exact); other
    store-level amounts go to an explicit 'Unallocated' row so totals always reconcile."""
    rows: dict[tuple, Components] = defaultdict(Components)
    orders: dict[tuple, int] = defaultdict(int)
    store_level: dict[UUID, Components] = defaultdict(Components)
    by_detail = group_by in ("region", "order")  # rows are destinations or orders
    for cell in book.cells:
        if (
            (cell.detail is None)
            if by_detail
            else (cell.variant is None and not cell.c.units and not cell.c.returned_units)
        ):
            store_level[cell.store["id"]] = store_level[cell.store["id"]] + cell.c
        else:
            key = (group_key(cell, group_by), cell.store["id"])
            rows[key] = rows[key] + cell.c
            # order-count cells carry distinct orders per destination / order
            orders[key] += cell.c.orders if by_detail else cell.product_orders
    unallocated = Components()
    for store_id, level in store_level.items():
        keys = [k for k in rows if k[1] == store_id]
        weights = [max(pnl.sales(rows[k]), ZERO) for k in keys]
        for name in (
            "payment_fees",
            "ad_spend",
            "ad_expenses",
            "variable_expenses",
            "indirect_expenses",
            "shipping_costs",
            "pick_pack",
            "return_costs",
        ):
            amount = getattr(level, name)
            if amount is None:  # unknown store-level cost stays unknown on every row
                for k in keys:
                    setattr(rows[k], name, None)
                continue
            if not amount:
                continue
            parts = calcs.allocate(amount, weights, ALLOCATION_QUANTUM)
            if not parts:
                setattr(unallocated, name, getattr(unallocated, name) + amount)
                unallocated.flags |= level.flags
            for k, part in zip(keys, parts, strict=False):
                setattr(rows[k], name, getattr(rows[k], name) + part)
                rows[k].flags |= level.flags
        if level.unclassified_fees or level.other_fees:
            unallocated.unclassified_fees += level.unclassified_fees
            unallocated.other_fees += level.other_fees
            unallocated.flags |= level.flags
        # Revenue-side amounts with no product (a refund with no line or units, a shipping-only
        # refund, B2B freight) are not allocated: they stay visible here so Σ rows == total.
        rest = Components()
        for name in ("gross", "promo", "shipping_charged", "output_tax", "refunded",
                     "refunded_tax", "tax_exclusive_sales", "tax_exclusive_refunds",
                     "d2c_sales", "orders"):  # fmt: skip
            setattr(rest, name, getattr(level, name))
        if rest != Components():
            unallocated = unallocated + rest
            unallocated.flags |= level.flags
    merged: dict[tuple, Components] = defaultdict(Components)
    merged_orders: dict[tuple, int] = defaultdict(int)
    for (gkey, store_id), comp in rows.items():
        merged[gkey] = merged[gkey] + comp
        merged_orders[gkey] += orders[(gkey, store_id)]
    out = []
    for (key, label), comp in merged.items():
        info = book.labels.get(UUID(key)) if group_by == "sku" and key != "unmapped" else None
        out.append(
            {
                "key": key,
                "label": label
                or (info["title"] if info else ("Unmapped SKU" if group_by == "sku" else key)),
                "sku": info["sku"] if info else None,
                "components": comp,
                "orders": merged_orders[(key, label)],
            }
        )
    out.sort(key=lambda r: pnl.sales(r["components"]), reverse=True)
    if unallocated != Components():
        out.append(
            {
                "key": "unallocated",
                "label": "Unallocated (account level)",
                "sku": None,
                "components": unallocated,
                "orders": unallocated.orders,
            }
        )
    return out
