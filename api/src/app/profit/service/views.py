"""Profit report views (spec §6.2 profit; WP-08 / WP-32 / WP-34): the bodies of the read-only
/profit endpoints, run inside one read transaction.

Money on the wire: {"amount": "<4 dp string>", "currency": "XXX"}; ratios: 4 dp strings or
null (GV-017/019/048). Null, never zero, for missing COGS / FX (flags explain why).
Stores outside the caller's profit.read market scope are simply absent (empty result).
"""

from datetime import date
from decimal import Decimal

from app.errors import AppError
from app.platform.http.report_query import Filters, money, ratio
from app.profit.domain import calcs, pnl
from app.profit.service import report
from app.profit.service.projections import data_as_of

MONEY = ("sales", "net_sales", "ad_cost", "expenses", "cogs", "gross_profit", "net_profit")
RATIOS = (
    "np_margin",
    "gp_margin",
    "roi",
    "roas",
    "poas",
    "mer",
    "tacos",
    "aov",
    "asp",  # CALC-016: money per unit, carried as a 4-dp string like aov
    "pct_refunds",
)
UNIT_RATIOS = {"pct_refunds"}  # counts only: an FX gap does not touch them


def fx_ratio(name: str, value: Decimal | None, flags) -> str | None:
    """A money-based ratio is unknown when a rate is missing: the converted sums behind it hold
    placeholder zeros, so it is null like the money itself (CALC-026; never a partial ratio)."""
    if "FX_MISSING" in flags and name not in UNIT_RATIOS:
        return None
    return ratio(value)


def sales_change(now: pnl.Components, before: pnl.Components, currency: str, flags) -> dict:
    """CALC-108 tile change on Sales. Unknown when either side needed a missing rate (like trends'
    compared()): placeholder-zero sums never become a change figure."""
    current, prior = pnl.sales(now), pnl.sales(before)
    if "FX_MISSING" in flags or "FX_MISSING" in before.flags:
        current = prior = None
    delta, pct = calcs.change(current, prior)
    return {"delta": money(delta, currency, flags), "pct": ratio(pct)}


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
    out.update({key: fx_ratio(key, m[key], flags) for key in RATIOS})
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


def context_of(conn, workspace, user, f: Filters):
    return report.context(conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency)


def envelope(conn, workspace, stores, currency, start, end, book=None) -> dict:
    return {
        "currency": currency,
        "from": start,
        "to": end,
        "stores": [
            {"id": s["id"], "name": s["name"], "market": s["market"], "currency": s["currency"]}
            for s in stores
        ],
        "data_as_of": data_as_of(conn, workspace, [s["id"] for s in stores]) if stores else None,
        "fx_rate_ids": sorted(book.lineage) if book else [],
    }


def period_range(conn, workspace, stores, f: Filters, today: date):
    first = report.first_day(conn, workspace, stores)
    return report.resolve_period(f.period, today, first, f.start, f.end)


def summary(conn, workspace, user, f: Filters) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
    body = envelope(conn, workspace, stores, currency, start, end, book)
    body["metrics"] = metrics_out(report.total(book.cells) if book else pnl.Components(), currency)
    return body


def tiles(conn, workspace, user, f: Filters) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start = report.month_start(report.shift_month(report.month_start(today), -1))
    book = report.build_book(conn, workspace, stores, start, today, currency) if stores else None
    body = envelope(conn, workspace, stores, currency, start, today, book)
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
            out["sales_vs_prior"] = sales_change(
                tile["components"], tile["prior_components"], currency, out["metrics"]["flags"]
            )
        body["tiles"].append(out)
    return body


def pnl_table(conn, workspace, user, f: Filters, grain, basis, compare) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    if grain == "day" and (end - start).days > 92:
        raise AppError(400, "VALIDATION_ERROR", "Daily P&L is limited to 93 days.")
    look = report.Lookups(conn, workspace)  # shared with the comparison book
    book = (
        report.build_book(conn, workspace, stores, start, end, currency, lookups=look)
        if stores
        else None
    )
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
        other = report.build_book(conn, workspace, stores, *window, currency, lookups=look)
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

    body = envelope(conn, workspace, stores, currency, start, end, book)
    body.update(
        {
            "grain": grain,
            "basis": basis,
            "compare": {"mode": compare, "from": window[0], "to": window[1]} if window else None,
            "columns": list(columns),
            "rows": [
                {
                    "line": name,
                    "values": [
                        money(per_column[k][0][name], currency, per_column[k][1]) for k in columns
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


def product_rows(conn, workspace, user, f: Filters, group_by) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
    body = envelope(conn, workspace, stores, currency, start, end, book)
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
