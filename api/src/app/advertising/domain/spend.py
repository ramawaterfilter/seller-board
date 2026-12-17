"""Manual ad spend (WP-37, REQ-117; CALC-079). Pure: a monthly total spread over the month's
days and the per-day plan of what to write. Spend only (marketing omitted v0.3)."""

from calendar import monthrange
from datetime import date
from decimal import Decimal

from app.profit.domain.calcs import allocate

Q4 = Decimal("0.0001")  # NUMERIC(18,4) storage quantum
ZERO = Decimal("0")


def spread_month(key: str, total: Decimal) -> dict[date, Decimal]:
    """`total` spread evenly over the days of month `key` (YYYY-MM, store calendar); the parts
    are exact 4-dp Decimals that sum back to the total (CALC-023 allocation)."""
    year, month = int(key[:4]), int(key[5:7])
    days = [date(year, month, d) for d in range(1, monthrange(year, month)[1] + 1)]
    return dict(zip(days, allocate(total, [Decimal(1)] * len(days), Q4), strict=True))


def plan(
    current: dict[date, tuple[str, Decimal]], wanted: dict[date, Decimal]
) -> tuple[dict[date, Decimal], int, int]:
    """(days to write, unchanged days, days superseded by API spend). An `api` row always wins
    (rule 15); a day whose manual spend already equals the wanted value (no row = 0) is left
    alone, so re-entering the same figures writes nothing."""
    writes, unchanged, superseded = {}, 0, 0
    for day, spend in wanted.items():
        source, old = current.get(day, ("csv_upload", ZERO))
        if source == "api":
            superseded += 1
        elif old == spend:
            unchanged += 1
        else:
            writes[day] = spend
    return writes, unchanged, superseded
