"""Inventory planning math (WP-15; CALC-037..040, 062..065, 086, 089, 092). Pure Decimal.

Units are whole numbers; velocity and money are exact Decimals; a zero velocity gives null
days (never infinity or 0). Reorder quantities round UP to MOQ / carton (a floor-like rule,
§3.1 ROUND_CEILING). Lead-time components and target days come from product settings.
"""

from collections.abc import Sequence
from decimal import ROUND_CEILING, Decimal

ZERO = Decimal("0")
DEFAULT_WEIGHTS = (
    Decimal("0.15"),
    Decimal("0.15"),
    Decimal("0.30"),
    Decimal("0.25"),
    Decimal("0.15"),
)
WINDOWS = (3, 7, 30, 60, 180)


def window_velocity(units: int, days: int, oos_days: int = 0) -> Decimal | None:
    """CALC-037 one window: units per in-stock day; no in-stock day -> null."""
    in_stock = days - oos_days
    return None if in_stock <= 0 else Decimal(units) / in_stock


def weighted_velocity(
    windows: Sequence[tuple[int, int, int]], weights=DEFAULT_WEIGHTS, season: Decimal = Decimal(1)
) -> Decimal | None:
    """CALC-037 (GV-063, GV-133): Σ weight × units / in-stock days over (days, units,
    in-stock days) windows; windows without stock days drop out and the remaining weights
    are renormalised; × seasonality coefficient."""
    parts = [
        (Decimal(w), Decimal(u) / s) for (d, u, s), w in zip(windows, weights, strict=True) if s > 0
    ]
    total_w = sum((w for w, _ in parts), ZERO)
    if not parts or total_w == 0:
        return None
    return sum((w * v for w, v in parts), ZERO) / total_w * season


def days_of_cover(available: int, reserved: int, velocity: Decimal | None) -> Decimal | None:
    """CALC-038 (GV-039): (available + reserved) / velocity; zero or unknown velocity -> null."""
    if not velocity:
        return None
    return Decimal(available + reserved) / velocity


def days_until_next_order(
    available, reserved, incoming, ordered, velocity, mfg, ship, buffer, pipeline: bool = False
) -> Decimal | None:
    """CALC-062 (GV-085 compat default; GV-142 with pipeline): days of cover minus the
    lead-time components; the optional basis also counts incoming and ordered stock."""
    stock = available + reserved + ((incoming + ordered) if pipeline else 0)
    cover = days_of_cover(stock, 0, velocity)
    return None if cover is None else cover - (mfg + ship + buffer)


def round_up(qty: Decimal, carton: int | None, moq: int | None) -> int:
    """Round a positive quantity UP to the carton multiple and to at least the MOQ."""
    if qty <= 0:
        return 0
    units = qty.to_integral_value(rounding=ROUND_CEILING)
    if carton and carton > 1:
        units = (units / carton).to_integral_value(rounding=ROUND_CEILING) * carton
    return int(max(units, moq or 0))


def reorder_raw(
    velocity: Decimal,
    days: int,
    pipeline: int,
    safety: int = 0,
    growth: Decimal = ZERO,
    season: Decimal = Decimal(1),
) -> Decimal:
    """CALC-039 (GV-038, GV-134): velocity × (1 + growth) × season × days + safety stock −
    stock and pipeline (available + reserved + incoming + ordered, each PO counted once)."""
    return velocity * (1 + growth) * season * days + safety - pipeline


def stock_value(
    units: int, unit_cogs: Decimal | None, price: Decimal | None, profit_per_unit: Decimal | None
) -> dict:
    """CALC-063 (GV-086): stock value at cost, potential sales and potential profit."""
    mul = lambda v: None if v is None else v * units  # noqa: E731
    return {
        "stock_value": mul(unit_cogs),
        "potential_sales": mul(price),
        "potential_profit": mul(profit_per_unit),
    }


def at_risk(
    reorder_qty: int,
    unit_cost: Decimal | None,
    velocity: Decimal | None,
    price: Decimal | None,
    profit_per_unit: Decimal | None,
    lead_days: int,
    days_of_stock: Decimal | None,
) -> dict:
    """CALC-064 (GV-087, PROPOSED): funds needed = reorder qty × unit cost; at risk =
    velocity × price | profit × min(30, max(0, lead − days of stock))."""
    gap = None if days_of_stock is None else min(Decimal(30), max(ZERO, lead_days - days_of_stock))
    risk = lambda v: None if v is None or gap is None or velocity is None else velocity * v * gap  # noqa: E731
    return {
        "funds_needed": None if unit_cost is None else unit_cost * reorder_qty,
        "sales_at_risk": risk(price),
        "profit_at_risk": risk(profit_per_unit),
    }


def missed_profit(oos_days: int, velocity: Decimal | None, profit_per_unit: Decimal | None):
    """CALC-065 (GV-088): stock-out days × velocity × average profit per unit."""
    if velocity is None or profit_per_unit is None:
        return None
    return oos_days * velocity * profit_per_unit


def profit_forecast(velocity: Decimal | None, available: int, profit_per_unit: Decimal | None):
    """CALC-089 (GV-129): min(velocity × 30, available) × profit per unit."""
    if velocity is None or profit_per_unit is None:
        return None
    return min(velocity * 30, Decimal(available)) * profit_per_unit


def landed_costs(
    units: Sequence[int], unit_prices: Sequence[Decimal], freight: Decimal
) -> list[Decimal]:
    """CALC-086 (GV-126): unit landed cost = unit price + freight allocated by units."""
    total = sum(units)
    per_unit = freight / total if total else ZERO
    return [p + per_unit for p in unit_prices]


def reconcile(
    open_: int, received: int, shipped: int, removed: int, adjust: int, close_reported: int | None
) -> dict:
    """CALC-040 (GV-052): open + received − shipped − removed ± adjustments vs the reported
    close; any difference is SHRINKAGE_OR_ERROR, a missing close is UNKNOWN."""
    calc = open_ + received - shipped - removed + adjust
    if close_reported is None:
        return {"close_calc": calc, "variance": None, "status": "UNKNOWN"}
    variance = close_reported - calc
    return {
        "close_calc": calc,
        "variance": variance,
        "status": "BALANCED" if variance == 0 else "SHRINKAGE_OR_ERROR",
    }


def pool_units(records: Sequence[dict], mapping: dict[str, str]) -> dict[str, int]:
    """CALC-092 (GV-132): locations that are the same physical warehouse are one pool; the
    pool is counted once (the largest report wins, never the sum)."""
    out: dict[str, int] = {}
    for r in records:
        warehouse = mapping.get(r["location"], r["location"])
        out[warehouse] = max(out.get(warehouse, 0), r["units"])
    return out
