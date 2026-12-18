"""SCR-015 / REQ-014 trends: one metric per product and month, the all-products row, a
run-rate forecast for the current month (CALC-045, estimate) and an optional comparison window
(REQ-118; ratios compare in points). Allocation per month as in the product table."""

import calendar
from decimal import Decimal

from app.platform.http.report_query import Filters, money, ratio
from app.profit.domain import calcs, pnl
from app.profit.service import report
from app.profit.service.views import (
    MONEY,
    RATIOS,
    context_of,
    envelope,
    metrics_out,
    period_range,
)

TREND_METRICS = (*MONEY, *RATIOS, "orders", "units", "returned_units")


def trends(conn, workspace, user, f: Filters, metric, compare) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    look = report.Lookups(conn, workspace)  # shared with the comparison book
    book = (
        report.build_book(conn, workspace, stores, start, end, currency, lookups=look)
        if stores
        else None
    )
    body = envelope(conn, workspace, stores, currency, start, end, book)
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
        other = report.build_book(conn, workspace, stores, *window, currency, lookups=look)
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
            "delta": None if d is None else (money(d, currency, []) if metric in MONEY else int(d)),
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
            "compare": {"mode": compare, "from": window[0], "to": window[1]} if window else None,
            "rows": rows,
        }
    )
    return body
