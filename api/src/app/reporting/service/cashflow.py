"""Cashflow (WP-25; SCR-112, CALC-073) and the journal export (SCR-113, CON-27 file).

Monthly cash in the reporting currency:
- payouts (estimate): net sales ex tax + channel fees (payment / other / unclassified, which
  the channel deducts) from the profit engine, until Shopify Payments payouts are imported
  (M9) and the settlement bridge (CALC-027) replaces the estimate;
- expenses: advertising, shipping, pick & pack, return costs and recorded expenses;
- goods: purchase orders at the month they were ordered (value + freight);
- investments, loans, dividends, other in / out and the opening balance: manual entries.
Running balance cash_t = cash_{t-1} + payouts + investments − expenses − goods − dividends;
the next month's net is the mean of the last three complete months (PROPOSED).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.profit.domain import pnl
from app.profit.service import report
from app.reporting.domain import finance

ZERO = Decimal("0")
JOURNAL_LINES = (
    "sales",
    "tax",
    "payment_fees",
    "other_fees",
    "unclassified_fees",
    "advertising",
    "shipping_costs",
    "pick_pack",
    "return_costs",
    "cogs",
    "expenses",
)
DEFAULT_ACCOUNTS = {
    "sales": "Sales",
    "tax": "Output tax payable",
    "payment_fees": "Payment processing fees",
    "other_fees": "Marketplace fees",
    "unclassified_fees": "Suspense - unclassified fees",
    "advertising": "Advertising",
    "shipping_costs": "Shipping and delivery",
    "pick_pack": "Fulfilment services",
    "return_costs": "Returns handling",
    "cogs": "Cost of goods sold",
    "expenses": "Operating expenses",
    "clearing": "Channel clearing",
}


def _months(start: date, end: date) -> list[str]:
    out, d = [], date(start.year, start.month, 1)
    while d <= end:
        out.append(d.strftime("%Y-%m"))
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def monthly(conn, workspace, stores, currency: str, start: date, end: date, today: date) -> dict:
    fx = report.fx_table(conn, workspace)
    months = _months(start, end)
    book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
    per = report.by_period(book, "month") if book else {}
    flows: dict = {m: defaultdict(Decimal) for m in months}
    missing_fx = False
    for m, c in per.items():
        if "FX_MISSING" in c.flags:
            missing_fx = True
        cm = pnl.cm_lines(c)
        f = flows[m]
        f["payouts"] = cm["net_sales"] + c.payment_fees + c.other_fees + c.unclassified_fees
        f["expenses"] = (
            pnl.advertising(c)
            + (c.shipping_costs or ZERO)
            + (c.pick_pack or ZERO)
            + (c.return_costs or ZERO)
            + c.indirect_expenses
            + c.variable_expenses
        )

    def convert(amount, cur, day):
        nonlocal missing_fx
        found = fx.rate(cur, currency, day)
        if found is None:
            missing_fx = True
            return ZERO
        return Decimal(amount) * found[0]

    for day, cur, value in conn.execute(
        text("""
        SELECT o.ordered_on, o.currency,
               o.freight + coalesce((SELECT sum(l.qty * l.unit_price) FROM inv.purchase_order_line l
                                     WHERE l.purchase_order_id = o.id), 0)
        FROM inv.purchase_order o WHERE o.workspace_id = :ws AND o.ordered_on BETWEEN :a AND :b
          AND o.status NOT IN ('draft', 'cancelled')"""),
        {"ws": workspace, "a": start, "b": end},
    ).all():
        flows[day.strftime("%Y-%m")]["goods"] += convert(value, cur, day)
    opening = ZERO
    entries = conn.execute(
        text("""
        SELECT day, kind, amount, currency FROM rep.cash_entry
        WHERE workspace_id = :ws AND deleted_at IS NULL AND day <= :b ORDER BY day"""),
        {"ws": workspace, "b": end},
    ).all()
    for day, kind, amount, cur in entries:
        value = convert(amount, cur, day)
        if kind == "opening" or day < start:
            sign = -1 if kind in ("dividend", "other_out") else 1
            opening += value * sign if kind != "opening" else value
            continue
        key = {
            "investment": "investments",
            "loan": "investments",
            "other_in": "investments",
            "dividend": "dividends",
            "other_out": "dividends",
        }[kind]
        flows[day.strftime("%Y-%m")][key] += value
    cash, rows, nets = opening, [], []
    for m in months:
        f = flows[m]
        new = finance.cash_step(
            cash, f["payouts"], f["investments"], f["expenses"], f["goods"], f["dividends"]
        )
        net = new - cash
        complete = m < today.strftime("%Y-%m")  # the month has fully elapsed
        rows.append(
            {
                "month": m,
                "opening": cash,
                "payouts": f["payouts"],
                "investments": f["investments"],
                "expenses": f["expenses"],
                "goods": f["goods"],
                "dividends": f["dividends"],
                "net": net,
                "closing": new,
                "complete": complete,
            }
        )
        if complete:
            nets.append(net)
        cash = new
    nxt = finance.forecast_next(nets)
    return {
        "rows": rows,
        "opening": opening,
        "forecast_next_net": nxt,
        "forecast_closing": None if nxt is None else cash + nxt,
        "fx_missing": missing_fx,
    }


def journal(conn, workspace, stores, currency: str, start: date, end: date, accounts: dict):
    """One balanced journal entry per month and store: P&L lines (signed: income credit, costs
    debit) against a channel clearing account. A CON-27 file export, not a posting."""
    if not stores:
        return []
    book = report.build_book(conn, workspace, stores, start, end, currency)
    grouped: dict = defaultdict(pnl.Components)
    for cell in book.cells:
        grouped[(cell.day.strftime("%Y-%m"), cell.store["name"])] += cell.c
    out = []
    for (month, store), c in sorted(grouped.items()):
        lines = pnl.compat_lines(c)
        values = {name: lines.get(name) for name in JOURNAL_LINES}
        if values["sales"] is not None and values["tax"] is not None:
            # Sales are tax-inclusive in compat mode: credit net sales and the tax liability.
            values["sales"], values["tax"] = values["sales"] + values["tax"], -values["tax"]
        if "FX_MISSING" in c.flags or any(v is None for v in values.values()):
            out.append(
                {
                    "month": month,
                    "store": store,
                    "account": None,
                    "debit": None,
                    "credit": None,
                    "memo": "Unavailable: missing COGS, FX rate or profile - fix before exporting",
                }
            )
            continue
        clearing = ZERO
        for name, value in values.items():
            if not value:
                continue
            debit, credit = (ZERO, value) if value > 0 else (-value, ZERO)
            clearing += value
            out.append(
                {
                    "month": month,
                    "store": store,
                    "account": accounts.get(name, DEFAULT_ACCOUNTS[name]),
                    "debit": debit,
                    "credit": credit,
                    "memo": f"{name} {month}",
                }
            )
        debit, credit = (clearing, ZERO) if clearing > 0 else (ZERO, -clearing)
        out.append(
            {
                "month": month,
                "store": store,
                "account": accounts.get("clearing", DEFAULT_ACCOUNTS["clearing"]),
                "debit": debit,
                "credit": credit,
                "memo": f"net to clearing {month}",
            }
        )
    return out
