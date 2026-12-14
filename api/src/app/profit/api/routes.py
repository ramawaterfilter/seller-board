"""Profit reporting API (spec §6.2 profit; WP-08 / WP-32 / WP-34). Read-only GET endpoints.

Money on the wire: {"amount": "<4 dp string>", "currency": "XXX"}; ratios: 4 dp strings or
null (GV-017/019/048). Null, never zero, for missing COGS / FX (flags explain why).
Stores outside the caller's profit.read market scope are simply absent (empty result).
"""

import calendar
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
    compare: Literal["none", "previous", "yoy"] = "none",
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
        window = report.compare_range(start, end, compare) if book else None
        prior = None
        if window:  # REQ-118: previous period or YoY, same filters
            other = report.build_book(conn, workspace, stores, *window, currency)
            prior = report.total(other.cells)
            book.lineage |= other.lineage

        def compared(name: str) -> dict:
            if prior is None:
                return {}
            now, before = lines_of(grand)[name], lines_of(prior)[name]
            if "FX_MISSING" in grand.flags or "FX_MISSING" in prior.flags:
                now = before = None
            delta, pct = calcs.change(now, before)
            return {
                "compare": money(before, currency, sorted(prior.flags)),
                "delta": money(delta, currency, []),
                "delta_pct": ratio(pct),
            }

        body = _envelope(conn, workspace, stores, currency, start, end, book)
        body.update(
            {
                "grain": grain,
                "basis": basis,
                "compare": {"mode": compare, "from": window[0], "to": window[1]}
                if window
                else None,
                "columns": list(columns),
                "rows": [
                    {
                        "line": name,
                        "values": [
                            money(per_column[k][0][name], currency, per_column[k][1])
                            for k in columns
                        ],
                        "total": money(lines_of(grand)[name], currency, sorted(grand.flags)),
                        **compared(name),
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


def _detail_rows(rows: list[dict]) -> tuple[list[dict], dict | None]:
    items = [r for r in rows if r["key"] != "unallocated"]
    rest = next((r for r in rows if r["key"] == "unallocated"), None)
    return items, rest


@router.get("/regions")
async def region_rows(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """SCR-014 / CALC-111: rows per ship-to region (IN-KA, GB-ENG), country-only or UNKNOWN.
    Store-level costs are allocated to a store's regions by sales share, as for products, so
    regions sum back to the P&L; costs of stores without sales stay 'unallocated'."""

    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        book = (
            report.build_book(conn, workspace, stores, start, end, currency, "region")
            if stores
            else None
        )
        body = _envelope(conn, workspace, stores, currency, start, end, book)
        items, rest = _detail_rows(report.products(book, "region") if book else [])

        def row(r):
            country, _, region = r["key"].partition("-")
            return {
                "key": r["key"],
                "country": None if r["key"] == "UNKNOWN" else country,
                "region": region or None,
                "detail": "unknown" if r["key"] == "UNKNOWN" else "region" if region else "country",
                "orders": r["orders"],
                "metrics": metrics_out(r["components"], currency),
            }

        body["items"] = [row(r) for r in items]
        body["unallocated"] = metrics_out(rest["components"], currency) if rest else None
        body["totals"] = metrics_out(
            report.total(book.cells) if book else pnl.Components(), currency
        )
        return body

    return await _run(request, workspace, build)


@router.get("/order-items")
async def order_items(
    request: Request,
    f: Annotated[Filters, Depends()],
    q: Annotated[str, Query(max_length=80)] = "",
    region: Annotated[str, Query(max_length=20)] = "",
    sort: Literal["date", "sales", "net_profit"] = "date",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """SCR-017 orders with their own P&L: order-linked amounts plus store-level fees, ads and
    expenses allocated by sales share (CALC-023), so the orders sum back to the P&L. Excluded
    orders (inclusion rules, RTO) are not listed; refunds count in the order they belong to."""

    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        book = (
            report.build_book(conn, workspace, stores, start, end, currency, "order")
            if stores
            else None
        )
        body = _envelope(conn, workspace, stores, currency, start, end, book)
        items, rest = _detail_rows(report.products(book, "order") if book else [])
        heads = read.order_headers(conn, workspace, [r["key"] for r in items])
        names = {s["id"]: s["name"] for s in stores}
        needle = q.strip().upper()
        rows = []
        for r in items:
            h = heads.get(r["key"])
            if h is None:  # defensive: every order row should have a header
                h = {"external_order_id": None, "order_ts": None, "skus": [], "variants": []}
            if region and report.region_key(h.get("ship_country"), h.get("ship_region")) != region:
                continue
            if needle and not (
                needle in (h["external_order_id"] or "").upper()
                or any(needle in (s or "").upper() for s in h["skus"])
            ):
                continue
            rows.append((r, h))
        key = {
            "date": lambda x: (x[1]["order_ts"] is not None, x[1]["order_ts"] or 0),
            "sales": lambda x: pnl.sales(x[0]["components"]),
            "net_profit": lambda x: pnl.compat_lines(x[0]["components"])["net_profit"]
            or Decimal("-1e30"),
        }[sort]
        rows.sort(key=key, reverse=True)

        def out(r, h):
            c = r["components"]
            placed = h["order_ts"]
            refunded = c.refunded > 0
            full = refunded and c.refunded >= c.gross - c.promo + c.shipping_charged
            labels = [book.labels.get(v, {}).get("title") for v in h["variants"]]
            return {
                "order_id": r["key"],
                "order_ref": h["external_order_id"],
                "placed_at": None
                if placed is None
                else placed.astimezone(report.ZoneInfo(h["timezone"])).isoformat(),
                "store": names.get(h.get("store_id")),
                "timezone": h.get("timezone"),
                "channel": h.get("channel"),
                "sales_channel": h.get("sales_channel_detail"),
                "payment_method": h.get("payment_method"),
                "region": report.region_key(h.get("ship_country"), h.get("ship_region"))
                if placed
                else None,
                "products": sorted(x for x in labels if x),
                "skus": sorted(s for s in h["skus"] if s),
                "status": h.get("status"),
                "refund_state": "full" if full else "partial" if refunded else "none",
                "metrics": metrics_out(c, currency),
            }

        body.update(
            {
                "total": len(rows),
                "offset": offset,
                "limit": limit,
                "items": [out(r, h) for r, h in rows[offset : offset + limit]],
                "unallocated": metrics_out(rest["components"], currency) if rest else None,
                "totals": metrics_out(
                    report.total(book.cells) if book else pnl.Components(), currency
                ),
            }
        )
        return body

    return await _run(request, workspace, build)


TREND_METRICS = (*MONEY, *RATIOS, "orders", "units", "returned_units")


@router.get("/trends")
async def trends(
    request: Request,
    f: Annotated[Filters, Depends()],
    metric: str = "sales",
    compare: Literal["none", "previous", "yoy"] = "none",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    """SCR-015 / REQ-014: one metric per product and month, the all-products row, a run-rate
    forecast for the current month (CALC-045, estimate) and an optional comparison window
    (REQ-118; ratios compare in points). Allocation per month as in the product table."""
    if metric not in TREND_METRICS:
        raise AppError(422, "VALIDATION_ERROR", "Unknown metric.")

    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
        body = _envelope(conn, workspace, stores, currency, start, end, book)
        cells = book.cells if book else []
        months = sorted({c.day.strftime("%Y-%m") for c in cells})
        by_month = {m: [c for c in cells if c.day.strftime("%Y-%m") == m] for m in months}
        value = lambda comp, scale=None: metrics_out(comp, currency, scale)[metric]  # noqa: E731
        sub = lambda cs: report.Book(currency, cs, labels=book.labels)  # noqa: E731
        monthly = {
            m: {r["key"]: r for r in report.products(sub(cs), "sku")} for m, cs in by_month.items()
        }
        whole = report.products(book, "sku") if book else []
        forecast_month = None
        if book and end == today and months and months[-1] == today.strftime("%Y-%m"):
            forecast_month = months[-1]
        scale = (today.day, calendar.monthrange(today.year, today.month)[1])
        window = report.compare_range(start, end, compare) if book else None
        prior: dict = {}
        prior_all = None
        if window:
            other = report.build_book(conn, workspace, stores, *window, currency)
            book.lineage |= other.lineage
            prior = {r["key"]: r["components"] for r in report.products(other, "sku")}
            prior_all = report.total(other.cells)

        def delta(now_comp, before_comp):
            if before_comp is None:
                return {"compare": None, "delta": None, "delta_pct": None}
            now, before = value(now_comp), value(before_comp)
            if metric in RATIOS:
                pp = None if now is None or before is None else Decimal(now) - Decimal(before)
                return {"compare": before, "delta": ratio(pp), "delta_pct": None}

            def num(v):
                return None if v is None else Decimal(v["amount"] if isinstance(v, dict) else v)

            d, pct = calcs.change(num(now), num(before))
            return {
                "compare": before,
                "delta": None
                if d is None
                else (money(d, currency, []) if metric in MONEY else int(d)),
                "delta_pct": ratio(pct),
            }

        def row(key, label, sku, total_comp, month_comp, before_comp):
            out = {
                "key": key,
                "label": label,
                "sku": sku,
                "values": [None if month_comp(m) is None else value(month_comp(m)) for m in months],
                "total": value(total_comp),
                "forecast": None
                if forecast_month is None or month_comp(forecast_month) is None
                else value(month_comp(forecast_month), scale),
            }
            if window:
                out.update(delta(total_comp, before_comp))
            return out

        total_all = report.total(cells) if book else pnl.Components()
        rows = [
            row(
                "all",
                "All filtered products",
                None,
                total_all,
                lambda m: report.total(by_month[m]),
                prior_all,
            )
        ]
        for r in whole:
            rows.append(
                row(
                    r["key"],
                    r["label"],
                    r["sku"],
                    r["components"],
                    lambda m, k=r["key"]: monthly[m][k]["components"] if k in monthly[m] else None,
                    prior.get(r["key"], pnl.Components()) if window else None,
                )
            )
        body.update(
            {
                "metric": metric,
                "months": months,
                "forecast_month": forecast_month,
                "compare": {"mode": compare, "from": window[0], "to": window[1]}
                if window
                else None,
                "rows": rows,
            }
        )
        return body

    return await _run(request, workspace, build)
