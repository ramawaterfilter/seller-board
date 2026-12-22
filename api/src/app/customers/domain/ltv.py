"""Customer economics (WP-14; CALC-033..036, CALC-084, CALC-106). Pure Decimal, no framework.

Buyer identity is (market, hashed customer id): the same person in two markets stays two
buyers (GV-036, REQ-171); orders without a customer id are not attributed to anyone.
Windows longer than the history they need are IMMATURE and their values null (GV-035).
Repeat buying is never called a subscription without a contract source (GV-037, REQ-172).
Acquisition spend is all advertising in the period: there is no attribution (v0.3).
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

ZERO = Decimal("0")


@dataclass(frozen=True)
class OrderFact:
    order_id: str
    buyer: tuple[str, str] | None  # (market, customer hash); None = identity unknown
    day: date
    sales: Decimal | None  # net sales ex tax (CALC-002)
    profit: Decimal | None  # net profit incl. allocated ads / expenses
    contribution: Decimal | None  # contribution before ads (CALC-013)
    units: int = 0
    lines: tuple = field(default=())  # (variant, units, sales, profit) per product line


def ratio(num: Decimal | None, den) -> Decimal | None:
    if num is None or den is None or den == 0:
        return None
    return Decimal(num) / Decimal(den)


def total(values: Iterable[Decimal | None]) -> Decimal | None:
    out = ZERO
    for v in values:
        if v is None:
            return None
        out += v
    return out


def buyer_count(buyers: Iterable[tuple[str, str]]) -> int:
    """GV-036: identities are counted per market; a shared hash across markets is two."""
    return len(set(buyers))


def brand_repeat_rate(orders: Iterable[tuple[str, str]]) -> Decimal | None:
    """CALC-083 (GV-123): buyers with 2+ orders of the same brand / distinct buyers. A buyer
    whose second order is another brand is not a repeat buyer; None without buyers."""
    counts: dict = defaultdict(int)
    for buyer, brand in orders:
        counts[(buyer, brand)] += 1
    buyers = {buyer for buyer, _ in counts}
    repeaters = {buyer for (buyer, _), n in counts.items() if n >= 2}
    return ratio(Decimal(len(repeaters)), len(buyers))


def is_mature(cohort_end: date, as_of: date, window_days: int) -> bool:
    """GV-035: a cohort can report an N-day value only when N days have passed since its
    last acquisition day."""
    return (as_of - cohort_end).days >= window_days


def ltv(value: Decimal | None, cohort_end: date, as_of: date, window_days: int):
    """CALC-033: (value, maturity); immature windows are null, never a partial number."""
    if not is_mature(cohort_end, as_of, window_days):
        return None, "IMMATURE"
    return value, "MATURE"


def repeat_label(order_days: Sequence[date], contract_source: str | None) -> dict:
    """CALC-035 / GV-037: two or more orders make a repeat buyer; only a contract source
    makes a subscription."""
    repeat = len(order_days) >= 2
    subscription = contract_source is not None
    return {
        "repeat_buyer": repeat,
        "subscription": subscription,
        "label": "SUBSCRIPTION" if subscription else "REPEAT_ORDERS" if repeat else "SINGLE_ORDER",
    }


def cac(acquisition_spend: Decimal | None, new_customers: int) -> Decimal | None:
    """CALC-034: acquisition spend / new customers; no new customers -> null."""
    return ratio(acquisition_spend, new_customers)


def payback_month(cac_: Decimal | None, monthly_contribution: Sequence[Decimal]):
    """CALC-036: first month (acquisition month = 1) whose cumulative contribution per buyer
    reaches CAC; never within the horizon -> None; a known zero CAC -> 0 + ZERO_CAC."""
    if cac_ is None:
        return None, None
    if cac_ == 0:
        return 0, "ZERO_CAC"
    running = ZERO
    for month, value in enumerate(monthly_contribution, start=1):
        running += value
        if running >= cac_:
            return month, None
    return None, None


def due_date(last_purchase: date, cycle_days: int) -> date:
    """CALC-106: next replenishment = last purchase of the product + its cycle."""
    return last_purchase + timedelta(days=cycle_days)


def repurchase_rate(buyers_due: int, repurchased: int) -> Decimal | None:
    """CALC-106: buyers who repurchased within cycle + grace / buyers who fell due."""
    return ratio(Decimal(repurchased), buyers_due)


def window_set(
    orders: Sequence[OrderFact],
    first_day: dict,
    start: date,
    end: date,
    ad_spend: Decimal | None,
) -> dict:
    """CALC-084 (GV-124) for orders with a known buyer in [start, end]: customers, new
    customers (first order ever inside the window), per-customer sales / units / orders /
    profit, repurchase rate, mean days between consecutive orders, CAC, ROAS and POAS."""
    inside = [o for o in orders if o.buyer and start <= o.day <= end]
    by_buyer: dict = defaultdict(list)
    for o in inside:
        by_buyer[o.buyer].append(o)
    customers = len(by_buyer)
    new = sum(1 for b in by_buyer if start <= first_day[b] <= end)
    sales = total(o.sales for o in inside)
    profit = total(o.profit for o in inside)
    gaps = []
    for items in by_buyer.values():
        days = sorted(o.day for o in items)
        gaps += [(b - a).days for a, b in zip(days, days[1:], strict=False)]
    return {
        "customers": customers,
        "new_customers": new,
        "sales_per_customer": ratio(sales, customers),
        "units_per_customer": ratio(Decimal(sum(o.units for o in inside)), customers),
        "orders_per_customer": ratio(Decimal(len(inside)), customers),
        "profit_per_customer": ratio(profit, customers),
        "repurchase_rate": ratio(
            Decimal(sum(1 for i in by_buyer.values() if len(i) >= 2)), customers
        ),
        "avg_days_between_orders": ratio(Decimal(sum(gaps)), len(gaps)),
        "cac": cac(ad_spend, new),
        "roas": ratio(sales, ad_spend),
        "poas": ratio(profit, ad_spend),
        "sales": sales,
        "profit": profit,
    }


def month_index(first: date, day: date) -> int:
    return (day.year - first.year) * 12 + day.month - first.month


def month_end(year: int, month: int) -> date:
    nxt = date(year + month // 12, month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def cohorts(
    orders: Sequence[OrderFact],
    first_day: dict,
    as_of: date,
    spend_by_month: dict[str, Decimal],
    metric: str = "retention",
    horizon: int = 24,
) -> list[dict]:
    """CALC-033..036 per acquisition month: new buyers, CAC, repeat rate, median days to the
    second order, payback month on contribution before ads, and month k cells (retention,
    cumulative sales or cumulative contribution per buyer). A month cell is IMMATURE until
    that calendar month has ended (REQ-171)."""
    members: dict[str, set] = defaultdict(set)
    for buyer, first in first_day.items():
        members[first.strftime("%Y-%m")].add(buyer)
    by_buyer: dict = defaultdict(list)
    for o in orders:
        if o.buyer:
            by_buyer[o.buyer].append(o)
    out = []
    for key in sorted(members):
        buyers = members[key]
        y, m = int(key[:4]), int(key[5:])
        start = date(y, m, 1)
        n = len(buyers)
        active: dict[int, set] = defaultdict(set)
        sales: dict[int, Decimal | None] = defaultdict(lambda: ZERO)
        contrib: dict[int, Decimal | None] = defaultdict(lambda: ZERO)
        seconds = []
        repeaters = 0
        for b in buyers:
            items = sorted(by_buyer[b], key=lambda o: o.day)
            if len(items) >= 2:
                repeaters += 1
                seconds.append((items[1].day - items[0].day).days)
            for o in items:
                k = month_index(start, o.day)
                active[k].add(b)
                sales[k] = None if sales[k] is None or o.sales is None else sales[k] + o.sales
                contrib[k] = (
                    None
                    if contrib[k] is None or o.contribution is None
                    else contrib[k] + o.contribution
                )
        cells, running_s, running_c = [], ZERO, ZERO
        per_buyer_contrib = []
        for k in range(horizon + 1):
            yy, mm = y + (m - 1 + k) // 12, (m - 1 + k) % 12 + 1
            if month_end(yy, mm) > as_of:
                cells.append("IMMATURE")
                continue
            running_s = None if running_s is None or sales[k] is None else running_s + sales[k]
            running_c = None if running_c is None or contrib[k] is None else running_c + contrib[k]
            per_buyer_contrib.append(ratio(contrib[k], n))
            value = {
                "retention": ratio(Decimal(len(active[k])), n),
                "sales": ratio(running_s, n),
                "contribution": ratio(running_c, n),
            }[metric]
            cells.append(value)
        spend = spend_by_month.get(key)
        cac_ = cac(spend, n)
        known = [c for c in per_buyer_contrib if c is not None]
        payback, flag = (
            payback_month(cac_, known) if len(known) == len(per_buyer_contrib) else (None, None)
        )
        out.append(
            {
                "cohort": key,
                "new_buyers": n,
                "acquisition_spend": spend,
                "cac": cac_,
                "repeat_rate": ratio(Decimal(repeaters), n),
                "median_days_to_second": Decimal(str(median(seconds))) if seconds else None,
                "payback_month": payback,
                "payback_flag": flag,
                "cells": cells,
            }
        )
    return out
