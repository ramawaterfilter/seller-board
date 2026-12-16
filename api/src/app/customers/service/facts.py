"""Order facts for customer economics, built from the profit engine at order grain so every
customer figure reconciles with the P&L (net sales ex tax, contribution before ads, net
profit incl. allocated fees, ads and expenses). Cross-context access goes through
profit.service.report only.
ponytail: rebuilt per request over the full history; materialize per order when slow."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.customers.domain import ltv
from app.customers.repo import read
from app.profit.domain import calcs, pnl
from app.profit.service import report

Q4 = Decimal("0.0001")


@dataclass
class History:
    orders: list[ltv.OrderFact]
    first_day: dict  # buyer -> first order day (all history)
    meta: dict  # order id -> buyer / store / brand facts
    spend: dict[date, Decimal]  # advertising per day (spend + flagged expenses)
    start: date | None  # first day of available history
    unknown: int  # orders without a buyer identity
    labels: dict
    fx_missing: bool


def history(conn, workspace, stores: list[dict], end: date, currency: str) -> History:
    start = report.first_day(conn, workspace, stores)
    if start is None or start > end:
        return History([], {}, {}, {}, start, 0, {}, False)
    book = report.build_book(conn, workspace, stores, start, end, currency, "order")
    spend: dict[date, Decimal] = defaultdict(Decimal)
    lines: dict[str, dict] = defaultdict(dict)
    fx_missing = False
    for cell in book.cells:
        fx_missing |= "FX_MISSING" in cell.c.flags
        if cell.c.ad_spend or cell.c.ad_expenses:
            spend[cell.day] += pnl.advertising(cell.c)
        if cell.detail and cell.variant:
            bucket = lines[cell.detail]
            bucket[cell.variant] = bucket.get(cell.variant, pnl.Components()) + cell.c
    rows = [r for r in report.products(book, "order") if r["key"] != "unallocated"]
    meta = read.order_buyers(conn, workspace, [r["key"] for r in rows])
    orders, unknown = [], 0
    for r in rows:
        m = meta.get(r["key"])
        if m is None:
            continue
        c = r["components"]
        bad = "FX_MISSING" in c.flags
        cm = pnl.cm_lines(c)
        profit = None if bad else pnl.compat_lines(c)["net_profit"]
        sales = None if bad else cm["net_sales"]
        parts = lines.get(r["key"], {})
        weights = [max(pnl.cm_lines(p)["net_sales"], Decimal(0)) for p in parts.values()]
        shares = calcs.allocate(profit, weights, Q4) if profit is not None and parts else []
        order_lines = tuple(
            (
                variant,
                comp.units,
                None if bad else pnl.cm_lines(comp)["net_sales"],
                shares[i] if shares else None,
            )
            for i, (variant, comp) in enumerate(parts.items())
        )
        buyer = (m["market"], str(m["customer_id"])) if m["customer_id"] else None
        unknown += buyer is None
        orders.append(
            ltv.OrderFact(
                r["key"],
                buyer,
                m["day"],
                sales,
                profit,
                None if bad else cm["contribution_before_ads"],
                c.units,
                order_lines,
            )
        )
    first: dict = {}
    for o in orders:
        if o.buyer and (o.buyer not in first or o.day < first[o.buyer]):
            first[o.buyer] = o.day
    return History(orders, first, meta, dict(spend), start, unknown, book.labels, fx_missing)


def spend_between(h: History, start: date, end: date) -> Decimal:
    return sum((v for d, v in h.spend.items() if start <= d <= end), Decimal(0))


# Read-only projections for the router (B1: routers never import repo/).
cycles = read.cycles
