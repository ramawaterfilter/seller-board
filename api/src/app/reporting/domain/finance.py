"""Finance math for reporting (WP-25; CALC-027, CALC-073). Pure Decimal."""

from collections.abc import Sequence
from decimal import Decimal

ZERO = Decimal("0")


def settlement_bridge(events_sum: Decimal, payout: Decimal, tolerance: Decimal = ZERO):
    """CALC-027 (GV-034): Σ events in a settlement vs the payout; any gap above the tolerance
    (default none: amounts are stored at 4 dp, a cent is real) is UNRECONCILED and shown, never
    absorbed. Not wired to a settlement read yet (WP-25; see STATUS.md)."""
    variance = events_sum - payout
    return variance, ("RECONCILED" if abs(variance) <= tolerance else "UNRECONCILED")


def cash_step(
    prev: Decimal,
    payouts: Decimal,
    investments: Decimal,
    expenses: Decimal,
    goods: Decimal,
    dividends: Decimal,
) -> Decimal:
    """CALC-073 (GV-098): cash_t = cash_{t-1} + payouts + investments − expenses − goods −
    dividends."""
    return prev + payouts + investments - expenses - goods - dividends


def forecast_next(last_nets: Sequence[Decimal]) -> Decimal | None:
    """CALC-073 (PROPOSED): next period's net = mean of the last three periods' nets."""
    nets = list(last_nets)[-3:]
    return None if len(nets) < 3 else sum(nets, ZERO) / 3
