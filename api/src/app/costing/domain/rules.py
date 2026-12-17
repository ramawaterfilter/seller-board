# ruff: noqa: E501
"""Pure costing rules (WP-09 / WP-07; cookbook): CALC-008 landed cost, CALC-005 bundle cost from
its components, CALC-087 product identity matching, CALC-009 return cost (COGS restored vs
unsellable loss) and CALC-082 refund booking period. Decimal only; None means unknown."""

from datetime import date
from decimal import Decimal

from app.profit.domain.calcs import recognized_on

ZERO = Decimal(0)
IDENTIFIERS = (
    "variant_gid",
    "asin",
    "sku",
    "ean",
    "upc",
)  # precedence: variant id / ASIN > SKU > barcode


def landed_unit(
    elements: dict[str, Decimal], units: Decimal, duty_policy: str = "in_cogs"
) -> Decimal | None:
    """CALC-008 (GV-012): (purchase + freight + duty + insurance + inbound + other) / units; duty
    stays out when it is booked as an expense instead. units <= 0 -> None (unknown)."""
    if units <= 0:
        return None
    total = sum((v for k, v in elements.items() if k != "duty" or duty_policy == "in_cogs"), ZERO)
    return total / units


def duty_expense(duty: Decimal, duty_policy: str) -> Decimal:
    """CALC-008 (GV-013): duty inside COGS is never also an expense."""
    return ZERO if duty_policy == "in_cogs" else duty


def bundle_unit_cost(components: list[tuple[Decimal | None, Decimal]]) -> Decimal | None:
    """CALC-005 allocation for bundles: Σ component unit cost x units per bundle; any unknown
    component cost makes the bundle cost unknown (never a partial sum)."""
    if not components or any(cost is None for cost, _ in components):
        return None
    return sum((cost * units for cost, units in components), ZERO)


def match_master(masters: list[dict], incoming: dict) -> str | None:
    """CALC-087 (GV-127): the one master sharing any identifier; none -> None; more than one ->
    'AMBIGUOUS_MATCH'."""
    found = {
        m["id"]
        for m in masters
        for k in IDENTIFIERS
        if incoming.get(k) and incoming.get(k) == m.get(k)
    }
    if len(found) > 1:
        return "AMBIGUOUS_MATCH"
    return next(iter(found), None)


def return_cost(
    condition: str,
    unit_cogs: Decimal,
    qty: int,
    disposal: Decimal = ZERO,
    recovery_pct: Decimal = ZERO,
    pending_unsellable: bool = True,
    policy: str = "only_restocked",
) -> dict:
    """CALC-009 (GV-016, GV-138): a sellable (restocked) return restores its COGS; an unsellable
    one does not, its loss is COGS x (1 - recovery) + disposal; pending counts as unsellable."""
    cond = "UNSELLABLE" if condition in ("PENDING", "UNKNOWN") and pending_unsellable else condition
    if policy == "zero_for_all" or cond == "SELLABLE":
        return {
            "cogs_restored": unit_cogs * qty,
            "unsellable_loss": ZERO,
            "saleable_delta": qty if cond == "SELLABLE" else 0,
        }
    if not ZERO <= recovery_pct <= 1:
        raise ValueError("RECOVERY_PCT_OUT_OF_RANGE")
    return {
        "cogs_restored": ZERO,
        "unsellable_loss": unit_cogs * qty * (1 - recovery_pct) + disposal,
        "saleable_delta": 0,
    }


def refund_period(order_day: date, refund_day: date, policy: str = "refund_date") -> str:
    """CALC-082 (GV-122): the month a refund is booked in."""
    return (order_day if policy == "order_date" else refund_day).strftime("%Y-%m")


def barcode_keys(barcode: str | None) -> tuple[str | None, str | None]:
    """A provider barcode (Shopify ProductVariant.barcode) -> (ean, upc) by GTIN length: 12 digits
    is a UPC-A, 8 / 13 / 14 digits an EAN / GTIN; anything else (blank, letters) is not stored."""
    value = (barcode or "").strip()
    if not value.isdigit():
        return None, None
    if len(value) == 12:
        return None, value
    if len(value) in (8, 13, 14):
        return value, None
    return None, None


def _expense_effect(e: dict | None, day: date):
    """What an expense contributes on `day` (None: nothing): indirect -> its recognized amount
    (CALC-024); variable -> the active rule's terms (its amount depends on that day's sales)."""
    if e is None or day < e["starts_on"] or (e.get("ends_on") and day > e["ends_on"]):
        return None
    if e["kind"] == "indirect":
        amount = recognized_on(
            e["frequency"], Decimal(e["amount"]), e["starts_on"], e.get("ends_on"), day
        )
        return (_str(e.get("store_id")), e["currency"], amount) if amount else None
    return (
        _str(e.get("store_id")),
        e["calc_basis"],
        _dec(e.get("rate")),
        _dec(e.get("amount")),
        e.get("currency"),
        bool(e.get("show_under_advertising")),
    )


def _str(v):
    return None if v is None else str(v)


def _dec(v):
    return None if v is None else Decimal(v)


def expense_changes_closed(old: dict | None, new: dict | None, closed: list[str]) -> str | None:
    """REQ-174: the first closed month ('YYYY-MM') whose expense lines would change when `old`
    becomes `new` (None = absent / deleted), else None. Ending or starting an expense after the
    last closed month is allowed."""
    for key in closed:
        start = date(int(key[:4]), int(key[5:7]), 1)
        day = start
        while day.month == start.month:
            if _expense_effect(old, day) != _expense_effect(new, day):
                return key
            day = date.fromordinal(day.toordinal() + 1)
    return None
