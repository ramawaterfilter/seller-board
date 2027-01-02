"""P&L components and the compat / contribution-margin stacks (CALC-050/051/052/013). Pure.

A `Components` bucket holds signed-source amounts already converted to one currency.
`compat_lines` is the Shopify stack (spec §3.10): Sales + Advertising + Shipping costs +
Pick & pack + Return costs + Payment fees + Unclassified fees + COGS + Tax (signed, costs
negative); net profit = gross profit + Expenses (indirect + variable, CALC-051). Variable
rules flagged "show under advertising" are part of the Advertising line (CALC-079).
Shipping costs and Pick & pack come from profiles (CALC-020/021, estimates); None means a
profile did not cover the order. Return costs (CALC-077, plus the RTO return leg CALC-104) work the
same way. `cm_lines` regroups the same inputs (variable before ads, indirect after,
CALC-011/013); net profit must be identical (GV-074).
"""

from dataclasses import dataclass, field, fields
from decimal import ROUND_HALF_EVEN, Decimal

from app.profit.domain import calcs

ZERO = Decimal("0")


@dataclass
class Components:
    gross: Decimal = ZERO  # item_price sums as charged
    promo: Decimal = ZERO
    shipping_charged: Decimal = ZERO
    output_tax: Decimal = ZERO  # item + shipping tax on sales
    refunded: Decimal = ZERO  # product + shipping principal refunded (same basis as gross)
    refunded_tax: Decimal = ZERO
    payment_fees: Decimal = ZERO  # signed (negative)
    unclassified_fees: Decimal = ZERO  # signed; Unclassified stays in totals (GV-011)
    other_fees: Decimal = ZERO  # signed; mapped lines without a dedicated stack row yet
    ad_spend: Decimal = ZERO  # positive spend
    shipping_costs: Decimal | None = ZERO  # positive; CALC-020 profile estimate
    pick_pack: Decimal | None = ZERO  # positive; CALC-021
    return_costs: Decimal | None = ZERO  # positive; CALC-077 / CALC-104 return leg
    ad_expenses: Decimal = ZERO  # positive; variable rules shown under advertising (CALC-079)
    variable_expenses: Decimal | None = ZERO  # positive; CALC-011 / CALC-091; None = unknown
    # free-goods cost (B2B FOC line without a cost, COGS_MISSING; GV-018 null, never 0)
    indirect_expenses: Decimal = ZERO  # positive; CALC-024 recognized amounts
    cogs: Decimal | None = ZERO  # positive cost; None = COGS_MISSING (GV-018)
    orders: int = 0
    units: int = 0
    returned_units: int = 0
    sellable_returns: int = 0
    tax_exclusive_sales: Decimal = ZERO  # output tax charged on top (exclusive stores)
    tax_exclusive_refunds: Decimal = ZERO
    d2c_sales: Decimal = ZERO  # compat Sales from D2C channels (MER numerator)
    flags: set[str] = field(default_factory=set)

    def __add__(self, other: "Components") -> "Components":
        merged = Components()
        for f in fields(self):
            a, b = getattr(self, f.name), getattr(other, f.name)
            if f.name == "flags":
                value = a | b
            elif a is None or b is None:
                value = None
            else:
                value = a + b
            setattr(merged, f.name, value)
        return merged


def sales(c: Components) -> Decimal:
    """Compat Sales (tax-inclusive as displayed): gross - discounts + shipping charged
    + tax charged on top (exclusive stores) - refunded principal (counted once, here)."""
    return (
        c.gross
        - c.promo
        + c.shipping_charged
        + c.tax_exclusive_sales
        - c.refunded
        - c.tax_exclusive_refunds
    )


def neg(value: Decimal | None) -> Decimal | None:
    return None if value is None else -value


def tax_line(c: Components) -> Decimal:
    """CALC-052 signed Tax line: output tax net of refunded tax."""
    return -(c.output_tax - c.refunded_tax)


def advertising(c: Components) -> Decimal:
    """CALC-079 advertising cost (positive): platform spend + flagged expenses. The register's
    third term, non-recoverable local GST on ads (calcs.advertising_cost, GV-103), is DEFERRED
    to WP-37: it needs a per-store ads-GST-recoverability setting and rate that do not exist
    yet (STATUS.md, calc audit 2026-12-22); until then India ITC on ads is treated as
    recoverable and the line carries no tax term."""
    return c.ad_spend + c.ad_expenses


def compat_lines(c: Components) -> dict[str, Decimal | None]:
    lines = {
        "sales": sales(c),
        "advertising": -advertising(c),
        "shipping_costs": neg(c.shipping_costs),
        "pick_pack": neg(c.pick_pack),
        "return_costs": neg(c.return_costs),
        "payment_fees": c.payment_fees,
        "unclassified_fees": c.unclassified_fees,
        "other_fees": c.other_fees,
        "cogs": neg(c.cogs),
        "tax": tax_line(c),
    }
    lines["gross_profit"] = calcs.gross_profit(*lines.values())
    lines["expenses"] = calcs.total([neg(c.indirect_expenses), neg(c.variable_expenses)])
    lines["net_profit"] = calcs.total([lines["gross_profit"], lines["expenses"]])
    return lines


def cm_lines(c: Components) -> dict[str, Decimal | None]:
    net = sales(c) + tax_line(c)  # net sales ex output tax (CALC-002)
    gp = calcs.gross_profit(
        net,
        neg(c.shipping_costs),
        neg(c.pick_pack),
        neg(c.return_costs),
        c.payment_fees,
        c.unclassified_fees,
        c.other_fees,
        neg(c.cogs),
    )
    chain = calcs.net_profit_chain(gp, c.variable_expenses, advertising(c), c.indirect_expenses)
    return {
        "net_sales": net,
        "shipping_costs": neg(c.shipping_costs),
        "pick_pack": neg(c.pick_pack),
        "return_costs": neg(c.return_costs),
        "payment_fees": c.payment_fees,
        "unclassified_fees": c.unclassified_fees,
        "other_fees": c.other_fees,
        "cogs": neg(c.cogs),
        "gross_profit": gp,
        "variable_expenses": neg(c.variable_expenses),
        "contribution_before_ads": chain["contribution_before_ads"],
        "advertising": -advertising(c),
        "contribution_after_ads": chain["contribution_after_ads"],
        "indirect_expenses": -c.indirect_expenses,
        "net_profit": chain["net_profit"],
    }


def same_at_storage_precision(a: Decimal | None, b: Decimal | None) -> bool:
    """§3.10 mode reconciliation: compat NP == CM NP exactly at 4 dp (NUMERIC(18,4)). FX
    conversion yields non-terminating Decimals, so the two groupings may differ in the 28th
    significant digit; comparing at storage precision is the specified identity."""
    if a is None or b is None:
        return a is b
    quantum = Decimal("0.0001")
    return a.quantize(quantum, rounding=ROUND_HALF_EVEN) == b.quantize(
        quantum, rounding=ROUND_HALF_EVEN
    )


def metrics(c: Components) -> dict:
    """Dashboard metrics for one bucket; ratios exact (quantized at the wire)."""
    compat, cm = compat_lines(c), cm_lines(c)
    flags = set(c.flags)
    if not same_at_storage_precision(compat["net_profit"], cm["net_profit"]):
        flags.add("PL_MODE_MISMATCH")  # a defect, never a tolerance (§3.10)
    if c.cogs is None:
        flags.add("COGS_MISSING")
    if c.shipping_costs is None:
        flags.add("SHIPPING_COST_MISSING")
    if c.pick_pack is None:
        flags.add("PICK_PACK_MISSING")
    if c.return_costs is None:
        flags.add("RETURN_COST_MISSING")
    if c.unclassified_fees:
        flags.add("UNCLASSIFIED_FEE")
    np = compat["net_profit"]
    return {
        "sales": compat["sales"],
        "net_sales": cm["net_sales"],
        "orders": c.orders,
        "units": c.units,
        "returned_units": c.returned_units,
        "ad_cost": advertising(c),
        "expenses": calcs.total([c.indirect_expenses, c.variable_expenses]),
        "cogs": c.cogs,
        "gross_profit": compat["gross_profit"],
        "net_profit": np,
        "np_margin": calcs.ratio(np, cm["net_sales"]),  # CALC-014 net basis (GV-135)
        "gp_margin": calcs.ratio(compat["gross_profit"], cm["net_sales"]),
        "roi": calcs.roi(np, c.cogs),
        "roas": calcs.roas(compat["sales"], advertising(c)),
        "poas": calcs.poas(np, advertising(c)),
        # D2C only, B2B excluded; a scope with no D2C sales has no MER (null, never 0.0000)
        "mer": calcs.roas(c.d2c_sales, advertising(c)) if c.d2c_sales else None,
        "tacos": calcs.tacos(advertising(c), compat["sales"]),
        "aov": calcs.aov(compat["sales"], c.orders),
        "asp": calcs.asp(cm["net_sales"], c.units, c.returned_units),  # CALC-016 ex tax
        "pct_refunds": calcs.units_ratio(c.returned_units, c.units),
        "flags": sorted(flags),
        "status": "incomplete"
        if flags
        & {
            "COGS_MISSING",
            "FX_MISSING",
            "PL_MODE_MISMATCH",
            "SHIPPING_COST_MISSING",
            "PICK_PACK_MISSING",
            "RETURN_COST_MISSING",
        }
        else "fresh",
    }
