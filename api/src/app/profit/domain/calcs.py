"""Profit calculations (cookbook CALC-xxx). Pure Decimal, no framework imports. WP-07/WP-08.

Rules (spec §3.1): exact Decimal arithmetic, no rounding here (quantize only at storage
or presentation); a zero or missing denominator gives None, never 0 or an exception;
aggregate ratios are ratios of sums; missing inputs propagate as None.
"""

import calendar
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

ZERO = Decimal("0")


def total(values: Iterable[Decimal | None]) -> Decimal | None:
    """Sum that stays None when any part is unknown (null propagation)."""
    result = ZERO
    for value in values:
        if value is None:
            return None
        result += value
    return result


def ratio(numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
    """CALC-014 style ratio: None when either side is unknown or the base is <= 0."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def gross_sales(items: Iterable[tuple[Decimal, int]]) -> Decimal:
    """CALC-001: sum(item_price * qty)."""
    return sum((price * qty for price, qty in items), ZERO)


def net_sales(gross: Decimal, promo: Decimal, refunded_principal: Decimal) -> Decimal:
    """CALC-002: gross - promo - refunded principal (deducted here, never also in refund cost)."""
    return gross - promo - refunded_principal


def ex_tax(amount_incl: Decimal, rate: Decimal) -> Decimal:
    """CALC-002 tax-inclusive price split: amount / (1 + rate)."""
    return amount_incl / (1 + rate)


def fees_by_taxonomy(fees: Iterable[tuple[str, Decimal]], known_codes: set[str]):
    """CALC-003: (total, unclassified) — unknown codes stay in the total (GV-011)."""
    fees = list(fees)
    unclassified = sum((amount for code, amount in fees if code not in known_codes), ZERO)
    return sum((amount for _, amount in fees), ZERO), unclassified


def refund_cost(refunded: Decimal, fee_reversal: Decimal, admin_fee: Decimal) -> Decimal:
    """CALC-004 (positive cost): refunded - fee reversal + admin fee."""
    return refunded - fee_reversal + admin_fee


def unit_cost_at(periods: Sequence[tuple[date, Decimal]], on: date) -> Decimal | None:
    """CALC-005 period method: cost of the latest period starting on or before `on`."""
    effective = [cost for start, cost in sorted(periods) if start <= on]
    return effective[-1] if effective else None


def cogs(unit_cost: Decimal | None, qty: int) -> Decimal | None:
    """CALC-005: qty x unit cost; None (COGS_MISSING) when no cost applies (GV-018)."""
    return None if unit_cost is None else unit_cost * qty


def gross_profit(*signed_lines: Decimal | None) -> Decimal | None:
    """CALC-010 / CALC-050: signed sum of P&L lines (costs negative)."""
    return total(signed_lines)


def net_profit_chain(
    gross_profit_: Decimal | None,
    variable_expenses: Decimal | None,
    ad_spend: Decimal | None,
    indirect: Decimal,
) -> dict:
    """CALC-013: GP -> contribution before ads -> after ads -> net profit (costs positive)."""
    before = (
        None
        if gross_profit_ is None or variable_expenses is None
        else gross_profit_ - variable_expenses
    )
    after = None if before is None or ad_spend is None else before - ad_spend
    return {
        "contribution_before_ads": before,
        "contribution_after_ads": after,
        "net_profit": None if after is None else after - indirect,
    }


def margin_of_rows(rows: Iterable[tuple[Decimal, Decimal]]) -> Decimal | None:
    """CALC-014: aggregate margin is the ratio of sums, never the mean of row margins."""
    rows = list(rows)
    return ratio(sum((p for p, _ in rows), ZERO), sum((s for _, s in rows), ZERO))


def roi(net_profit: Decimal | None, cogs_: Decimal | None) -> Decimal | None:
    """CALC-015: net profit / |COGS|; None when COGS is 0 or unknown."""
    if net_profit is None or cogs_ is None or cogs_ == 0:
        return None
    return net_profit / abs(cogs_)


def asp(revenue: Decimal, units_sold: int, units_refunded: int) -> Decimal | None:
    """CALC-016: revenue / non-refunded units."""
    return ratio(revenue, Decimal(units_sold - units_refunded))


def aov(sales: Decimal, orders: int) -> Decimal | None:
    """CALC-017: compat Sales / orders."""
    return ratio(sales, Decimal(orders))


def run_rate(mtd: Decimal | None, elapsed_days: int, days_in_month: int) -> Decimal | None:
    """CALC-045: MTD / elapsed x days in month (a run rate, not a prediction)."""
    if mtd is None or elapsed_days <= 0:
        return None
    return mtd / elapsed_days * days_in_month


def change(current: Decimal | None, prior: Decimal | None) -> tuple[Decimal | None, Decimal | None]:
    """CALC-108: (delta, delta / |prior|); pct is None when prior is 0 or unknown."""
    if current is None or prior is None:
        return None, None
    delta = current - prior
    return delta, None if prior == 0 else delta / abs(prior)


def fx(amount: Decimal | None, rate: Decimal | None) -> Decimal | None:
    """CALC-026: amount x rate chosen by policy (the caller picks the dated rate)."""
    if amount is None or rate is None:
        return None
    return amount * rate


def advertising_cost(
    platform_spend: Iterable[Decimal],
    flagged_expenses: Decimal,
    local_tax_rate: Decimal,
    tax_recoverable: bool,
) -> Decimal:
    """CALC-079 (positive cost): spend + flagged expenses + non-recoverable local tax on spend."""
    spend = sum(platform_spend, ZERO)
    tax = ZERO if tax_recoverable else spend * local_tax_rate
    return spend + flagged_expenses + tax


def split_ad_spend(
    connector_spend: Decimal,
    settlement: Iterable[tuple[str, Decimal]],
    mapping: dict[str, str],
    spend_source: str,
) -> dict[str, Decimal]:
    """CALC-079 / GV-155: each ad account's spend is counted once; the other source is memo."""
    lines: dict[str, Decimal] = {}
    settled_ads = ZERO
    for code, amount in settlement:
        line = mapping.get(code, "unclassified")
        if line == "advertising":
            settled_ads += amount
        else:
            lines[line] = lines.get(line, ZERO) + amount
    counted, excluded = (
        (connector_spend, settled_ads)
        if spend_source == "connector"
        else (settled_ads, connector_spend)
    )
    return {**lines, "advertising": counted, "excluded": excluded}


def roas(sales: Decimal | None, ad_spend: Decimal | None) -> Decimal | None:
    """CALC-059 blended ROAS (and MER on D2C sales): sales / ad spend."""
    return ratio(sales, ad_spend)


def poas(net_profit: Decimal | None, ad_spend: Decimal | None) -> Decimal | None:
    """CALC-059 POAS: net profit / ad spend."""
    return ratio(net_profit, ad_spend)


def tacos(ad_cost: Decimal | None, sales: Decimal | None) -> Decimal | None:
    """CALC-030: advertising cost / compat (tax-inclusive) Sales."""
    return ratio(ad_cost, sales)


def units_ratio(part: int, whole: int) -> Decimal | None:
    """CALC-053 % refunds (returned / sold) and CALC-054 sellable returns %."""
    return ratio(Decimal(part), Decimal(whole))


def allocate(amount: Decimal, weights: Sequence[Decimal], quantum: Decimal) -> list[Decimal]:
    """CALC-023: proportional split quantized to `quantum`; the rounding remainder goes to
    the largest weight (never a zero-weight row, also for negative amounts) so the parts
    always sum to the total (allocation conservation)."""
    weight_sum = sum(weights, ZERO)
    if not weights or weight_sum <= 0:
        return []
    parts = [(amount * w / weight_sum).quantize(quantum, rounding=ROUND_HALF_EVEN) for w in weights]
    largest = max(range(len(parts)), key=lambda i: weights[i])
    parts[largest] += amount - sum(parts, ZERO)
    return parts


def cogs_pct(net_sales_item: Decimal, pct: Decimal) -> Decimal:
    """CALC-005 percentage variant: COGS as a fraction of the item's net sales."""
    return net_sales_item * pct


def freshness(age_hours: Decimal, max_age_hours: Decimal) -> str:
    """CALC-013 / GV-046: a source older than its window is STALE; values are kept, never 0."""
    return "STALE" if age_hours > max_age_hours else "FRESH"


def amortize(fee: Decimal, days_in_month: int, day_count: int) -> Decimal:
    """CALC-024 / GV-026: a monthly amount spread evenly over the days of its month."""
    return fee / days_in_month * day_count


def recognized_on(
    frequency: str, amount: Decimal, starts_on: date, ends_on: date | None, day: date
) -> Decimal:
    """CALC-024 recognition schedule: the part of an indirect expense booked on `day`."""
    if day < starts_on or (ends_on is not None and day > ends_on):
        return ZERO
    month_days = calendar.monthrange(day.year, day.month)[1]
    if frequency == "one_time":
        return amount if day == starts_on else ZERO
    if frequency == "daily":
        return amount
    if frequency == "weekly":
        return amount if (day - starts_on).days % 7 == 0 else ZERO
    if frequency == "monthly":
        return amount if day.day == min(starts_on.day, month_days) else ZERO
    if frequency == "monthly_amortized":
        return amortize(amount, month_days, 1)
    raise ValueError(f"unknown frequency {frequency}")


def variable_expense(
    basis: str,
    *,
    rate: Decimal | None,
    amount: Decimal | None,
    sales: Decimal,
    orders: int,
    units: int,
    ad_spend: Decimal,
) -> Decimal:
    """CALC-091 variable expense bases (costs positive)."""
    if basis == "pct_of_sales":
        return sales * rate
    if basis == "pct_ad_spend":
        return ad_spend * rate
    if basis == "per_order":
        return amount * orders
    if basis == "per_unit":
        return amount * units
    raise ValueError(f"unknown basis {basis}")


def mixed_order_shipping(item_costs: Sequence[Decimal], policy: str) -> Decimal:
    """CALC-020 (GV-022/023): a multi-product order costs the sum or the highest item."""
    if not item_costs:
        return ZERO
    return max(item_costs) if policy == "highest" else sum(item_costs, ZERO)


def pick_pack(
    per_order: Decimal,
    per_item: Decimal,
    items: int,
    first_x: int | None = None,
    first_x_rate: Decimal | None = None,
) -> Decimal:
    """CALC-021 (GV-024): per order + per item, with a different rate for the first X items."""
    if first_x is None or first_x_rate is None:
        return per_order + per_item * items
    first = min(items, first_x)
    return per_order + first_x_rate * first + per_item * (items - first)


def payment_fee_estimate(
    amount: Decimal, platform_pct: Decimal, gateway_pct: Decimal, fixed: Decimal
) -> Decimal:
    """CALC-022 (GV-020/021/136): (platform % + gateway %) x captured amount + fixed fee."""
    return (platform_pct + gateway_pct) * amount + fixed


def actual_or_estimate(actual: Decimal | None, estimate: Decimal | None):
    """CALC-022 / CALC-105: an actual replaces its estimate, never both (rule 15)."""
    return (actual, "actual") if actual is not None else (estimate, "estimate")


def effective_profile(profiles: Sequence[dict], day: date, variant=None) -> dict | None:
    """CALC-020 precedence (GV-137): a product-specific profile beats any general one; within
    the same specificity the latest start on or before `day` wins."""
    live = [
        p
        for p in profiles
        if p["starts_on"] <= day and (p.get("ends_on") is None or p["ends_on"] >= day)
    ]
    specific = [p for p in live if variant is not None and p.get("variant_id") == variant]
    general = [p for p in live if p.get("variant_id") is None]
    for group in (specific, general):
        if group:
            return max(group, key=lambda p: p["starts_on"])
    return None


def matching_rules(order: dict, rules: Sequence[dict]) -> list[dict]:
    """CALC-090 (GV-130): inclusion rules that exclude this order, by status, sales channel
    or tag; an empty list means the order is included. The SQL projection in
    profit.repo.read mirrors this predicate."""
    channel = order.get("sales_channel_detail") or order.get("channel")
    return [
        r
        for r in rules
        if (r["rule_type"] == "status" and r["value"] == order.get("status"))
        or (r["rule_type"] == "channel" and r["value"] == channel)
        or (r["rule_type"] == "tag" and r["value"] in (order.get("tags") or ()))
    ]


def return_costs(
    items: int,
    packages: int,
    ship_per_item: Decimal,
    proc_per_package: Decimal,
    proc_per_item: Decimal,
    surcharge: Decimal,
) -> dict[str, Decimal]:
    """CALC-077 (GV-101): return shipping per item, processing per package and per item,
    plus the destination-country surcharge (once per returned order)."""
    return {
        "return_shipping": ship_per_item * items,
        "return_processing": proc_per_package * packages + proc_per_item * items,
        "surcharge": surcharge,
    }


def rto_cost(forward: Decimal, return_leg: Decimal, cod_fee: Decimal, damage: Decimal) -> Decimal:
    """CALC-104 (GV-118): an RTO order's sale is excluded but forward + return + COD fee +
    return damage are retained as costs."""
    return forward + return_leg + cod_fee + damage


def by_region(rows: Iterable[tuple[str, Decimal]]) -> dict[str, Decimal]:
    """CALC-111 (GV-149): amounts summed per region key; UNKNOWN stays its own region and is
    never spread over known ones."""
    out: dict[str, Decimal] = {}
    for key, amount in rows:
        out[key] = out.get(key, ZERO) + amount
    return out


# --- WP-36: channel & entity mix, consolidation, targets (replica M13) ------------------


def shares(parts: dict[str, Decimal | None]) -> dict[str, Decimal | None]:
    """CALC-101 / GV-139: each part over the sum of parts (ratio of sums); None when the total
    is 0 or any part is unknown."""
    whole = total(parts.values())
    return {k: None if not whole or v is None else v / whole for k, v in parts.items()}


def consolidate(entities: dict[str, dict[str, Decimal | None]]) -> dict:
    """CALC-101 / CALC-100 (GV-114): entity totals include their intercompany B2B sales; the
    consolidated view is every entity minus those intercompany sales (the 'b2b_intercompany'
    channel), all already in the reporting currency at ledger FX (CALC-026)."""
    entity_totals = {name: total(ch.values()) for name, ch in entities.items()}
    eliminated = total(ch.get("b2b_intercompany") or ZERO for ch in entities.values())
    grand = total(entity_totals.values())
    return {
        "entity_totals": entity_totals,
        "eliminated": eliminated,
        "consolidated": None if grand is None or eliminated is None else grand - eliminated,
    }


def variance(
    actual: Decimal | None, target: Decimal | None
) -> tuple[Decimal | None, Decimal | None]:
    """CALC-107 / GV-120: (actual - target, variance / target); pct None when the target is 0."""
    if actual is None or target is None:
        return None, None
    diff = actual - target
    return diff, None if target == 0 else diff / target


def period_end_fx(amounts: Iterable[Decimal | None], rate: Decimal | None) -> Decimal | None:
    """CALC-081 / GV-121: display-only conversion of the period's source amounts at the rate of
    the last day of the period (the ledger keeps CALC-026 line-wise rates)."""
    return fx(total(amounts), rate)


def unrealised_profit(
    ic_sales: Decimal | None, ic_cost: Decimal | None, unsold_share: Decimal | None
) -> Decimal | None:
    """CALC-110 / GV-148: intercompany margin still in the buyer's closing stock, eliminated from
    consolidated gross profit. ic_cost is a positive magnitude (cookbook exception list)."""
    if ic_sales is None or ic_cost is None or unsold_share is None:
        return None
    return (ic_sales - ic_cost) * unsold_share
