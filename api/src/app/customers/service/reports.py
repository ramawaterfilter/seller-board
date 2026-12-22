"""Customer economics reports (WP-14; SCR-050/051/052/132) built on order facts from the
profit engine (`facts.py`). Buyers appear only as pseudonyms (market + hashed id prefix). No
attribution, campaigns or contact data (v0.3). Each report runs in one read transaction and
returns the response body: money as 4-dp strings with currency, ratios as 4-dp strings, null
never coerced to 0."""

import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from app.customers.domain import ltv
from app.customers.service import cycles as cycle_store
from app.customers.service import facts
from app.profit.service import report

Q4 = Decimal("0.0001")
WINDOWS = {"short": (3, 6, 12, 24), "long": (12, 24, 36, 48)}


def money(v, currency):
    if v is None:
        return None
    return {
        "amount": format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f"),
        "currency": currency,
    }


def ratio(v):
    return None if v is None else format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")


def months_back(end: date, months: int) -> date:
    """First day of a trailing window of `months` calendar months ending on `end`."""
    y, m = divmod(end.year * 12 + end.month - 1 - months, 12)
    m += 1
    return date(y, m, min(end.day, calendar.monthrange(y, m)[1])) + timedelta(days=1)


def pseudonym(buyer) -> str:
    return f"BUY-{buyer[0]}-{buyer[1][:8].upper()}"


async def _run(db, workspace, fn):
    async with db.transaction(workspace) as session:
        return await session.run_sync(fn)


def _scope(conn, workspace, user_id, f, window: str):
    stores, currency, today = report.context(
        conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
    )
    if window == "current":
        start, end = report.resolve_period(
            f.period, today, report.first_day(conn, workspace, stores), f.start, f.end
        )
    else:
        end = today
        start = months_back(end, int(window))
    return stores, currency, today, start, end


def _envelope(stores, currency, start, end, h: facts.History, today) -> dict:
    return {
        "currency": currency,
        "from": start,
        "to": end,
        "as_of": today,
        "history_from": h.start,
        "history_incomplete": h.start is None or start < h.start,
        "unknown_buyer_orders": h.unknown,
        "flags": ["FX_MISSING"] if h.fx_missing else [],
        "stores": [{"id": s["id"], "name": s["name"], "market": s["market"]} for s in stores],
    }


async def ltv_overview(db, workspace, user_id, f, window: str, products: str):
    """SCR-050: CALC-084 window set, the buyers in it and product value per trailing window
    (CALC-033); windows reaching before the available history are flagged incomplete."""

    def build(conn):
        stores, currency, today, start, end = _scope(conn, workspace, user_id, f, window)
        h = facts.history(conn, workspace, stores, end, currency)
        body = _envelope(stores, currency, start, end, h, today)
        s = ltv.window_set(h.orders, h.first_day, start, end, facts.spend_between(h, start, end))
        body["kpis"] = {
            "customers": s["customers"],
            "new_customers": s["new_customers"],
            "sales_per_customer": money(s["sales_per_customer"], currency),
            "units_per_customer": ratio(s["units_per_customer"]),
            "orders_per_customer": ratio(s["orders_per_customer"]),
            "profit_per_customer": money(s["profit_per_customer"], currency),
            "repurchase_rate": ratio(s["repurchase_rate"]),
            "avg_days_between_orders": ratio(s["avg_days_between_orders"]),
            "cac": money(s["cac"], currency),
            "roas": ratio(s["roas"]),
            "poas": ratio(s["poas"]),
        }
        per: dict = defaultdict(
            lambda: {"orders": 0, "units": 0, "sales": Decimal(0), "profit": Decimal(0)}
        )
        seen: dict = {}
        for o in h.orders:
            if not o.buyer or not start <= o.day <= end:
                continue
            p = per[o.buyer]
            p["orders"] += 1
            p["units"] += o.units
            p["sales"] = None if p["sales"] is None or o.sales is None else p["sales"] + o.sales
            p["profit"] = (
                None if p["profit"] is None or o.profit is None else p["profit"] + o.profit
            )
            first, last = seen.get(o.buyer, (o.day, o.day))
            seen[o.buyer] = (min(first, o.day), max(last, o.day))
            p["meta"] = h.meta[o.order_id]
        top = sorted(per.items(), key=lambda kv: kv[1]["sales"] or Decimal(-1), reverse=True)[:100]
        body["buyers"] = [
            {
                "buyer": pseudonym(b),
                "market": b[0],
                "store": p["meta"]["store"],
                "channel": p["meta"]["channel"],
                "orders": p["orders"],
                "units": p["units"],
                "sales": money(p["sales"], currency),
                "profit": money(p["profit"], currency),
                "first_purchase": h.first_day[b],
                "last_purchase": seen[b][1],
                "label": ltv.repeat_label([b] * p["orders"], None)["label"],
            }
            for b, p in top
        ]
        body["buyer_total"] = len(per)
        windows = WINDOWS[products]
        rows: dict = {}
        for months in windows:
            w_start = months_back(end, months)
            acc: dict = defaultdict(
                lambda: {
                    "buyers": set(),
                    "orders": set(),
                    "units": 0,
                    "sales": Decimal(0),
                    "profit": Decimal(0),
                }
            )
            for o in h.orders:
                if not o.buyer or not w_start <= o.day <= end:
                    continue
                for variant, units, sales, profit in o.lines:
                    a = acc[variant]
                    a["buyers"].add(o.buyer)
                    a["orders"].add(o.order_id)
                    a["units"] += units
                    a["sales"] = None if a["sales"] is None or sales is None else a["sales"] + sales
                    a["profit"] = (
                        None if a["profit"] is None or profit is None else a["profit"] + profit
                    )
            for variant, a in acc.items():
                n = len(a["buyers"])
                label = h.labels.get(variant, {})
                row = rows.setdefault(
                    variant,
                    {
                        "key": str(variant),
                        "label": label.get("title"),
                        "sku": label.get("sku"),
                        "windows": {},
                    },
                )
                row["windows"][str(months)] = {
                    "buyers": n,
                    "sales_per_buyer": money(ltv.ratio(a["sales"], n), currency),
                    "units_per_buyer": ratio(ltv.ratio(Decimal(a["units"]), n)),
                    "orders_per_buyer": ratio(ltv.ratio(Decimal(len(a["orders"])), n)),
                    "profit_per_buyer": money(ltv.ratio(a["profit"], n), currency),
                    "incomplete_history": h.start is None or w_start < h.start,
                }
        body["product_windows"] = [str(m) for m in windows]
        body["products"] = sorted(rows.values(), key=lambda r: r["label"] or "")
        return body

    return await _run(db, workspace, build)


async def cohort_table(db, workspace, user_id, f, metric: str):
    """SCR-051: acquisition-month cohorts up to today (CALC-033..036). CAC uses all
    advertising in the cohort month (no attribution); payback counts the acquisition month
    as month 1 on contribution before ads; incomplete months are IMMATURE."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
        )
        h = facts.history(conn, workspace, stores, today, currency)
        by_month: dict = defaultdict(Decimal)
        for day, v in h.spend.items():
            by_month[day.strftime("%Y-%m")] += v
        rows = ltv.cohorts(h.orders, h.first_day, today, dict(by_month), metric)
        body = _envelope(stores, currency, h.start or today, today, h, today)
        cell = (lambda v: ratio(v)) if metric == "retention" else (lambda v: money(v, currency))
        body["metric"] = metric
        body["cohorts"] = [
            {
                "cohort": r["cohort"],
                "new_buyers": r["new_buyers"],
                "acquisition_spend": money(r["acquisition_spend"], currency),
                "cac": money(r["cac"], currency),
                "repeat_rate": ratio(r["repeat_rate"]),
                "median_days_to_second": ratio(r["median_days_to_second"]),
                "payback_month": r["payback_month"],
                "payback_flag": r["payback_flag"],
                "cells": [c if c == "IMMATURE" else cell(c) for c in r["cells"]],
            }
            for r in rows
        ]
        return body

    return await _run(db, workspace, build)


async def repeat_report(db, workspace, user_id, f, window: str):
    """SCR-052 by brand: buyers, repeat buyers (2+ orders in the window), orders per repeat
    buyer, and repeat sales (each buyer's 2nd and later orders ever). Repeat orders are never
    labelled subscriptions: no contract source is connected (REQ-172, F-F04 CONDITIONAL)."""

    def build(conn):
        stores, currency, today, start, end = _scope(conn, workspace, user_id, f, window)
        h = facts.history(conn, workspace, stores, end, currency)
        body = _envelope(stores, currency, start, end, h, today)
        rank: dict = {}
        for o in sorted((o for o in h.orders if o.buyer), key=lambda o: (o.day, o.order_id)):
            rank[o.order_id] = rank.get(o.buyer, 0) + 1
            rank[o.buyer] = rank[o.order_id]
        groups: dict = defaultdict(
            lambda: {
                "orders": defaultdict(int),
                "pairs": [],
                "sales": Decimal(0),
                "repeat": Decimal(0),
            }
        )
        for o in h.orders:
            if not o.buyer or not start <= o.day <= end:
                continue
            brand = h.meta[o.order_id]["brand"]
            g = groups[brand]
            g["orders"][o.buyer] += 1
            g["pairs"].append((o.buyer, brand))
            g["sales"] = None if g["sales"] is None or o.sales is None else g["sales"] + o.sales
            if rank[o.order_id] >= 2:
                g["repeat"] = (
                    None if g["repeat"] is None or o.sales is None else g["repeat"] + o.sales
                )
        body["brands"] = []
        for brand, g in sorted(groups.items()):
            buyers = len(g["orders"])
            repeaters = [n for n in g["orders"].values() if n >= 2]
            body["brands"].append(
                {
                    "brand": brand,
                    "buyers": buyers,
                    "repeat_buyers": len(repeaters),
                    "repeat_rate": ratio(ltv.brand_repeat_rate(g["pairs"])),  # CALC-083
                    "orders_per_repeat_buyer": ratio(
                        ltv.ratio(Decimal(sum(repeaters)), len(repeaters))
                    ),
                    "sales": money(g["sales"], currency),
                    "repeat_sales": money(g["repeat"], currency),
                    "repeat_share": ratio(ltv.ratio(g["repeat"], g["sales"])),
                }
            )
        body["subscriptions"] = {"source": None, "label": "REPEAT_ORDERS"}
        return body

    return await _run(db, workspace, build)


async def replenishment(db, workspace, user_id, f, horizon: int):
    """SCR-132 / CALC-106: per configured product, buyers whose next purchase falls due
    within `horizon` days (or is overdue and not yet repurchased) and the repurchase rate
    over purchases whose cycle plus grace has already passed."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
        )
        cycles = cycle_store.cycles(conn, workspace)
        h = facts.history(conn, workspace, stores, today, currency) if cycles else None
        body = {"as_of": today, "horizon": horizon, "cycles": cycles, "products": [], "due": []}
        if not h:
            return body
        purchases: dict = defaultdict(list)
        for o in h.orders:
            if o.buyer:
                for variant, *_ in o.lines:
                    purchases[(variant, o.buyer)].append(o.day)
        for c in cycles:
            due_n = repurchased = 0
            for (variant, buyer), days in purchases.items():
                if variant != c["variant_id"]:
                    continue
                days = sorted(set(days))
                for i, day in enumerate(days):
                    due = ltv.due_date(day, c["cycle_days"])
                    if due + timedelta(days=c["grace_days"]) <= today:
                        due_n += 1
                        nxt = days[i + 1] if i + 1 < len(days) else None
                        repurchased += nxt is not None and nxt <= due + timedelta(
                            days=c["grace_days"]
                        )
                last = days[-1]
                due = ltv.due_date(last, c["cycle_days"])
                if due <= today + timedelta(days=horizon):
                    body["due"].append(
                        {
                            "buyer": pseudonym(buyer),
                            "market": buyer[0],
                            "sku": c["sku"],
                            "title": c["title"],
                            "last_purchase": last,
                            "due_date": due,
                            "status": "overdue" if due < today else "due",
                            "days": (due - today).days,
                        }
                    )
            body["products"].append(
                {
                    "variant_id": c["variant_id"],
                    "sku": c["sku"],
                    "title": c["title"],
                    "cycle_days": c["cycle_days"],
                    "grace_days": c["grace_days"],
                    "buyers_due": due_n,
                    "repurchased": repurchased,
                    "repurchase_rate": ratio(ltv.repurchase_rate(due_n, repurchased)),
                }
            )
        # Closest to today first: just overdue and soon due before long-lapsed buyers.
        body["due"].sort(key=lambda d: (abs(d["days"]), d["due_date"], d["buyer"]))
        return body

    return await _run(db, workspace, build)
