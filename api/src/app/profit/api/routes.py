"""Profit reporting API (spec §6.2 profit; WP-08 / WP-32 / WP-34). Read-only GET endpoints.

Money on the wire: {"amount": "<4 dp string>", "currency": "XXX"}; ratios: 4 dp strings or
null (GV-017/019/048). Null, never zero, for missing COGS / FX (flags explain why).
Stores outside the caller's profit.read market scope are simply absent (empty result).
"""

import re
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal

from app.errors import AppError
from app.profit.domain import calcs, pnl
from app.profit.repo import read
from app.profit.service import report
from app.workspace.api.deps import current_user, database, selected_workspace
from fastapi import APIRouter, Depends, Query, Request

router = APIRouter(prefix="/profit", tags=["profit"])
Q4 = Decimal("0.0001")
PERIODS = ("today", "yesterday", "mtd", "last_month", "all", "custom")
MONEY = ("sales", "net_sales", "ad_cost", "expenses", "cogs", "gross_profit", "net_profit")
RATIOS = ("np_margin", "gp_margin", "roi", "roas", "poas", "mer", "tacos", "aov", "pct_refunds")


class Filters:
    def __init__(
        self,
        entity: str = "consolidated",
        channel: str = "",
        store: str = "",
        period: str = "mtd",
        start: Annotated[date | None, Query(alias="from")] = None,
        end: Annotated[date | None, Query(alias="to")] = None,
        currency: str = "",
    ):
        if period not in PERIODS:
            raise AppError(422, "VALIDATION_ERROR", "Unknown period.")
        if currency and not re.fullmatch(r"[A-Z]{3}", currency):
            raise AppError(422, "VALIDATION_ERROR", "Currency must be an ISO 4217 code.")
        if period == "custom" and (start is None or end is None or start > end):
            raise AppError(422, "VALIDATION_ERROR", "Custom periods need from <= to.")
        self.entity, self.channel, self.store = entity, channel, store
        self.period, self.start, self.end, self.currency = period, start, end, currency


def money(value: Decimal | None, currency: str, flags) -> dict | None:
    if value is None or "FX_MISSING" in flags:
        return None
    return {
        "amount": format(value.quantize(Q4, rounding=ROUND_HALF_EVEN), "f"),
        "currency": currency,
    }


def ratio(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Q4, rounding=ROUND_HALF_EVEN), "f")


def metrics_out(components: pnl.Components, currency: str, scale=None) -> dict:
    m = pnl.metrics(components)
    flags = m["flags"]
    if scale:  # CALC-045 run-rate forecast: money and counts scaled, ratios unchanged
        elapsed, days = scale
        for key in MONEY:
            m[key] = calcs.run_rate(m[key], elapsed, days)
        for key in ("orders", "units", "returned_units"):
            m[key] = int(calcs.run_rate(Decimal(m[key]), elapsed, days).quantize(Decimal(1)))
        flags = sorted({*flags, "ESTIMATE"})
    out = {key: money(m[key], currency, flags) for key in MONEY}
    out.update({key: ratio(m[key]) for key in RATIOS})
    out.update(
        {
            "orders": m["orders"],
            "units": m["units"],
            "returned_units": m["returned_units"],
            "flags": flags,
            "status": "incomplete" if m["status"] == "incomplete" else "fresh",
        }
    )
    return out


async def _run(request: Request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return await session.run_sync(fn)


def _context(conn, workspace, user, f: Filters):
    settings = read.workspace_settings(conn, workspace)
    stores = report.scope_stores(
        read.visible_stores(conn, workspace, user["id"]), f.entity, f.channel, f.store
    )
    currency = f.currency or settings["reporting_currency"]
    tz = stores[0]["timezone"] if len(stores) == 1 else settings["timezone"]
    return stores, currency, report.today_in(tz)


def _envelope(conn, workspace, stores, currency, start, end, book=None) -> dict:
    return {
        "currency": currency,
        "from": start,
        "to": end,
        "stores": [
            {"id": s["id"], "name": s["name"], "market": s["market"], "currency": s["currency"]}
            for s in stores
        ],
        "data_as_of": read.data_as_of(conn, workspace, [s["id"] for s in stores])
        if stores
        else None,
        "fx_rate_ids": sorted(book.lineage) if book else [],
    }


def _range(conn, workspace, stores, f: Filters, today: date):
    first = read.first_order_day(conn, workspace, [s["id"] for s in stores]) if stores else None
    return report.resolve_period(f.period, today, first, f.start, f.end)


@router.get("/summary")
async def summary(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
        body = _envelope(conn, workspace, stores, currency, start, end, book)
        body["metrics"] = metrics_out(
            report.total(book.cells) if book else pnl.Components(), currency
        )
        return body

    return await _run(request, workspace, build)


@router.get("/tiles")
async def tiles(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start = report.month_start(report.shift_month(report.month_start(today), -1))
        book = (
            report.build_book(conn, workspace, stores, start, today, currency) if stores else None
        )
        body = _envelope(conn, workspace, stores, currency, start, today, book)
        body["today"] = today
        body["tiles"] = []
        for tile in report.tiles(book or report.Book(currency, []), today):
            out = {
                "key": tile["key"],
                "from": tile["from"],
                "to": tile["to"],
                "prior": tile["prior"],
                "metrics": metrics_out(tile["components"], currency, tile.get("scale")),
            }
            if tile["prior_components"] is not None:
                current = pnl.sales(tile["components"])
                prior = pnl.sales(tile["prior_components"])
                delta, pct = calcs.change(current, prior)  # CALC-108 on Sales
                out["sales_vs_prior"] = {
                    "delta": money(delta, currency, out["metrics"]["flags"]),
                    "pct": ratio(pct),
                }
            body["tiles"].append(out)
        return body

    return await _run(request, workspace, build)


@router.get("/pnl")
async def pnl_table(
    request: Request,
    f: Annotated[Filters, Depends()],
    grain: Literal["day", "month"] = "month",
    basis: Literal["compat", "cm"] = "compat",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        if grain == "day" and (end - start).days > 92:
            raise AppError(422, "VALIDATION_ERROR", "Daily P&L is limited to 93 days.")
        book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
        columns = report.by_period(book, grain) if book else {}
        lines_of = pnl.compat_lines if basis == "compat" else pnl.cm_lines
        grand = report.total(book.cells) if book else pnl.Components()
        configured = book.configured if book else set()
        optional = {
            "shipping_costs": "shipping",
            "pick_pack": "pick_pack",
            "return_costs": "returns",
        }
        line_names = [
            name
            for name in lines_of(pnl.Components())
            if name not in optional or optional[name] in configured
        ]
        per_column = {k: (lines_of(c), sorted(c.flags)) for k, c in columns.items()}
        body = _envelope(conn, workspace, stores, currency, start, end, book)
        body.update(
            {
                "grain": grain,
                "basis": basis,
                "columns": list(columns),
                "rows": [
                    {
                        "line": name,
                        "values": [
                            money(per_column[k][0][name], currency, per_column[k][1])
                            for k in columns
                        ],
                        "total": money(lines_of(grand)[name], currency, sorted(grand.flags)),
                    }
                    for name in line_names
                ],
                "metrics": metrics_out(grand, currency),
            }
        )
        return body

    return await _run(request, workspace, build)


@router.get("/products")
async def product_rows(
    request: Request,
    f: Annotated[Filters, Depends()],
    group_by: Literal["sku", "store", "entity", "channel"] = "sku",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
        body = _envelope(conn, workspace, stores, currency, start, end, book)
        body["group_by"] = group_by
        body["items"] = [
            {
                "key": r["key"],
                "label": r["label"],
                "sku": r["sku"],
                "orders": r["orders"],
                "metrics": metrics_out(r["components"], currency),
            }
            for r in (report.products(book, group_by) if book else [])
        ]
        return body

    return await _run(request, workspace, build)
