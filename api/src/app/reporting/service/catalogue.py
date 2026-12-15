"""Reports catalogue (WP-11; SCR-110, REQ-150). Every report is built from the same
services as the screens (profit engine, customers, inventory, cashflow), so an export
matches what the screen shows for the same filters. Money is in the reporting currency;
unknown values stay empty."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.customers.service import facts as customer_facts
from app.inventory.service import planner as inventory
from app.profit.domain import pnl
from app.profit.service import report
from app.reporting.service import cashflow
from app.reporting.service.files import Column, Table

METRICS = [
    ("orders", "integer", "Orders placed (inclusion rules applied)"),
    ("units", "integer", "Net units sold"),
    ("sales", "money", "Sales incl. tax, net of refunds (compat CALC-050)"),
    ("net_sales", "money", "Net sales ex tax (CALC-002)"),
    ("ad_cost", "money", "Advertising: spend + flagged expenses (CALC-079)"),
    ("cogs", "money", "Cost of goods (CALC-005); empty = COGS missing"),
    ("gross_profit", "money", "Gross profit (CALC-051)"),
    ("net_profit", "money", "Net profit after expenses (CALC-051)"),
    ("np_margin", "ratio", "Net profit / net sales ex tax (CALC-014)"),
]
METRIC_CALCS = ["CALC-002", "CALC-005", "CALC-014", "CALC-050", "CALC-051", "CALC-079"]


@dataclass
class Scope:
    conn: object
    workspace: object
    user_id: object
    stores: list
    currency: str
    today: date
    start: date
    end: date


def _metric_values(c: pnl.Components) -> list:
    m = pnl.metrics(c)
    fx_missing = "FX_MISSING" in c.flags
    out = []
    for key, kind, _ in METRICS:
        v = m[key]
        out.append(None if (kind == "money" and fx_missing) else v)
    return out + [" ".join(sorted(set(m["flags"])))]


def _metric_columns(first: list[Column]) -> list[Column]:
    return (
        first
        + [Column(k, t, d) for k, t, d in METRICS]
        + [Column("flags", "text", "Data-quality flags")]
    )


def _book(s: Scope, grain: str = "variant"):
    return (
        report.build_book(s.conn, s.workspace, s.stores, s.start, s.end, s.currency, grain)
        if s.stores
        else None
    )


def dashboard(s: Scope, grain: str) -> Table:
    book = _book(s)
    rows = (
        [[k, *_metric_values(c)] for k, c in sorted(report.by_period(book, grain).items())]
        if book
        else []
    )
    label = "day" if grain == "day" else "month"
    return Table(
        f"dashboard_by_{label}",
        f"Dashboard by {label}",
        f"Key profit figures per {label}.",
        s.currency,
        _metric_columns(
            [Column(label, "date" if grain == "day" else "text", f"Store-local {label}")]
        ),
        rows,
        METRIC_CALCS,
    )


def products(s: Scope) -> Table:
    book = _book(s)
    rows = (
        [
            [r["label"], r["sku"], *_metric_values(r["components"])]
            for r in report.products(book, "sku")
        ]
        if book
        else []
    )
    return Table(
        "products",
        "Sales and profit by product",
        "Product rows; store-level fees and advertising are "
        "allocated by sales share (CALC-023); account-level remainders are the 'Unallocated' row.",
        s.currency,
        _metric_columns([Column("product", "text", "Product title"), Column("sku", "text", "SKU")]),
        rows,
        [*METRIC_CALCS, "CALC-023"],
    )


def orders(s: Scope) -> Table:
    book = _book(s, "order")
    rows = []
    if book:
        items = [r for r in report.products(book, "order") if r["key"] != "unallocated"]
        heads = report.order_headers(s.conn, s.workspace, [r["key"] for r in items])
        for r in items:
            h = heads.get(r["key"], {})
            placed = h.get("order_ts")
            rows.append(
                [
                    h.get("external_order_id"),
                    placed.date() if placed else None,
                    ", ".join(sorted(x for x in h.get("skus", []) if x)),
                    report.region_key(h.get("ship_country"), h.get("ship_region")) if h else None,
                    *_metric_values(r["components"]),
                ]
            )
        rows.sort(key=lambda x: (x[1] or date.min, x[0] or ""), reverse=True)
    return Table(
        "orders",
        "Orders with profit",
        "One row per order; store-level costs allocated by sales share.",
        s.currency,
        _metric_columns(
            [
                Column("order", "text", "Order reference"),
                Column("placed_on", "date", "Order date (UTC date)"),
                Column("skus", "text", "SKUs on the order"),
                Column("destination", "text", "Ship-to region key (CALC-111)"),
            ]
        ),
        rows,
        [*METRIC_CALCS, "CALC-023", "CALC-111"],
    )


def sales_by_product_month(s: Scope) -> Table:
    book = _book(s)
    months: list[str] = []
    grid: dict = defaultdict(dict)
    labels: dict = {}
    if book:
        by_month: dict = defaultdict(list)
        for cell in book.cells:
            by_month[cell.day.strftime("%Y-%m")].append(cell)
        months = sorted(by_month)
        for m in months:
            sub = report.Book(s.currency, by_month[m], labels=book.labels)
            for r in report.products(sub, "sku"):
                c = r["components"]
                grid[r["key"]][m] = None if "FX_MISSING" in c.flags else pnl.sales(c)
                labels[r["key"]] = (r["label"], r["sku"])
    rows = [
        [*labels[k], *[grid[k].get(m) for m in months]]
        for k in sorted(labels, key=lambda k: labels[k][0])
    ]
    return Table(
        "sales_by_product_month",
        "Sales by product and month",
        "Sales incl. tax per product and month.",
        s.currency,
        [
            Column("product", "text", "Product title"),
            Column("sku", "text", "SKU"),
            *[Column(m, "money", f"Sales in {m}") for m in months],
        ],
        rows,
        ["CALC-050"],
    )


def pnl_report(s: Scope) -> Table:
    book = _book(s)
    per = dict(sorted(report.by_period(book, "month").items())) if book else {}
    names = list(pnl.compat_lines(pnl.Components()))
    lines = {m: pnl.compat_lines(c) for m, c in per.items()}
    total = pnl.compat_lines(report.total(book.cells)) if book else {}
    rows = [
        [n, *[None if "FX_MISSING" in per[m].flags else lines[m][n] for m in per], total.get(n)]
        for n in names
    ]
    return Table(
        "pnl",
        "Profit and loss (compat mode)",
        "Signed P&L lines per month: costs negative, summed in line order (CALC-050 / CALC-051).",
        s.currency,
        [
            Column("line", "text", "P&L line"),
            *[Column(m, "money", f"Month {m}") for m in per],
            Column("total", "money", "Period total"),
        ],
        rows,
        ["CALC-050", "CALC-051", "CALC-052"],
    )


def repeat_customers(s: Scope) -> Table:
    h = customer_facts.history(s.conn, s.workspace, s.stores, s.end, s.currency)
    groups: dict = defaultdict(lambda: defaultdict(int))
    for o in h.orders:
        if o.buyer and s.start <= o.day <= s.end:
            groups[h.meta[o.order_id]["brand"]][o.buyer] += 1
    rows = []
    for brand, buyers in sorted(groups.items()):
        rep = [n for n in buyers.values() if n >= 2]
        rows.append(
            [
                brand,
                len(buyers),
                len(rep),
                Decimal(len(rep)) / len(buyers) if buyers else None,
                Decimal(sum(rep)) / len(rep) if rep else None,
            ]
        )
    return Table(
        "repeat_customers",
        "Repeat customers by brand",
        "Buyers with two or more orders of the brand in "
        "the period (CALC-083); repeat orders, not subscriptions.",
        None,
        [
            Column("brand", "text", "Brand of the store"),
            Column("buyers", "integer", "Identified buyers"),
            Column("repeat_buyers", "integer", "Buyers with 2+ orders"),
            Column("repeat_rate", "ratio", "Repeat buyers / buyers"),
            Column("orders_per_repeat_buyer", "number", "Orders per repeat buyer"),
        ],
        rows,
        ["CALC-035", "CALC-083"],
        [f"{h.unknown} orders without a buyer identity are excluded."],
    )


def stock(s: Scope) -> Table:
    rows_in, _ = inventory.planner(s.conn, s.workspace, s.stores, s.currency, s.today)
    cols = [
        ("warehouse", "text", "Warehouse code"),
        ("sku", "text", "SKU"),
        ("available", "integer", "Available units"),
        ("reserved", "integer", "Reserved units"),
        ("incoming", "integer", "Shipped, not received"),
        ("ordered", "integer", "On order, not shipped"),
        ("velocity", "number", "Weighted units / day (CALC-037)"),
        ("days_of_cover", "number", "(available + reserved) / velocity (CALC-038)"),
        ("days_until_next_order", "number", "Cover − lead time (CALC-062)"),
        ("reorder_qty", "integer", "Reorder units, carton / MOQ (CALC-039)"),
        ("status", "text", "Planner status"),
        ("stock_value", "money", "Units × unit COGS (CALC-063)"),
        ("missed_profit", "money", "Stock-out days × velocity × profit (CALC-065)"),
    ]
    rows = [[r[k] for k, _, _ in cols] for r in rows_in]
    return Table(
        "stock",
        "Stock and reorder planner",
        f"Planner as of {s.today}.",
        s.currency,
        [Column(*c) for c in cols],
        rows,
        ["CALC-037", "CALC-038", "CALC-039", "CALC-062", "CALC-063", "CALC-065"],
    )


def stock_history(s: Scope) -> Table:
    whs = inventory.visible_warehouses(s.conn, s.workspace, s.stores)
    cols = [
        ("warehouse", "text", "Warehouse code"),
        ("sku", "text", "SKU"),
        ("open", "integer", "Units at the opening count"),
        ("received", "integer", "Received"),
        ("shipped", "integer", "Shipped (sales)"),
        ("removed", "integer", "Removed"),
        ("adjust", "integer", "Adjustments"),
        ("close_calc", "integer", "Calculated close"),
        ("close_reported", "integer", "Counted close"),
        ("variance", "integer", "Counted − calculated"),
        ("status", "text", "BALANCED / SHRINKAGE_OR_ERROR / UNKNOWN"),
    ]
    rows = [
        [r[k] for k, _, _ in cols]
        for r in inventory.reconciliation(s.conn, s.workspace, whs, s.start, s.end)
    ]
    return Table(
        "stock_history",
        "Stock reconciliation",
        "Open + received − shipped − removed ± adjustments vs the counted close (CALC-040).",
        None,
        [Column(*c) for c in cols],
        rows,
        ["CALC-040"],
    )


def cash(s: Scope) -> Table:
    res = cashflow.monthly(s.conn, s.workspace, s.stores, s.currency, s.start, s.end, s.today)
    keys = [
        ("month", "text", "Month"),
        ("opening", "money", "Opening cash"),
        ("payouts", "money", "Estimated payouts"),
        ("investments", "money", "Investments, loans, other in"),
        ("expenses", "money", "Operating cash out"),
        ("goods", "money", "Purchase orders"),
        ("dividends", "money", "Dividends, other out"),
        ("net", "money", "Net change"),
        ("closing", "money", "Closing cash"),
    ]
    rows = [[r[k] for k, _, _ in keys] for r in res["rows"]]
    notes = ["Payouts are estimated from net sales and channel fees until payouts are imported."]
    if res["fx_missing"]:
        notes.append("Some amounts had no FX rate and are missing.")
    return Table(
        "cashflow",
        "Cashflow",
        "Running cash balance (CALC-073, PROPOSED).",
        s.currency,
        [Column(*k) for k in keys],
        rows,
        ["CALC-073"],
        notes,
    )


REPORTS = {
    "dashboard_by_day": ("Dashboard by day", lambda s: dashboard(s, "day")),
    "dashboard_by_month": ("Dashboard by month", lambda s: dashboard(s, "month")),
    "products": ("Sales and profit by product", products),
    "orders": ("Orders with profit", orders),
    "sales_by_product_month": ("Sales by product and month", sales_by_product_month),
    "pnl": ("Profit and loss (compat mode)", pnl_report),
    "repeat_customers": ("Repeat customers by brand", repeat_customers),
    "stock": ("Stock and reorder planner", stock),
    "stock_history": ("Stock reconciliation", stock_history),
    "cashflow": ("Cashflow", cash),
}


def build(conn, workspace, user_id, code: str, f) -> Table:
    stores, currency, today = report.context(
        conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
    )
    start, end = report.resolve_period(
        f.period, today, report.first_day(conn, workspace, stores), f.start, f.end
    )
    table = REPORTS[code][1](Scope(conn, workspace, user_id, stores, currency, today, start, end))
    table.params = {
        "period": f.period,
        "from": str(start),
        "to": str(end),
        "entity": f.entity,
        "channel": f.channel,
        "store": f.store,
        "currency": currency,
    }
    return table
