"""Money Back math (WP-16; CALC-044, CALC-068..071). Pure Decimal, no framework.

Candidates are estimates to investigate, never booked income: a credit counts only when it
is recorded on a claim. Values use unit COGS (conservative, PROPOSED basis, GV-096).
"""

from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal("0")


def realization(claimed: Decimal, credits: list[Decimal]) -> dict:
    """CALC-044 (GV-050): realized total, open remainder and realization rate."""
    realized = sum(credits, ZERO)
    return {
        "realized_total": realized,
        "open": max(claimed - realized, ZERO),
        "rate": None if claimed == 0 else realized / claimed,
    }


def claim_status(claimed: Decimal, realized: Decimal, current: str) -> str:
    """Filed -> partial -> realized as credits arrive; rejected / withdrawn stay as set."""
    if current in ("rejected", "withdrawn"):
        return current
    if realized <= 0:
        return current if current in ("filed", "appealed") else "filed"
    return "realized" if realized >= claimed else "partial"


def reimbursement_gap(unit_cogs: Decimal | None, reimbursed_per_unit: Decimal, units: int):
    """CALC-068 (GV-092): max(0, unit COGS − reimbursement per unit) × units."""
    if unit_cogs is None:
        return None
    return max(ZERO, unit_cogs - reimbursed_per_unit) * units


def fee_overcharge(new_fee: Decimal, ref_fee: Decimal, units: int, tolerance: Decimal) -> Decimal:
    """CALC-069 (GV-094): (new − reference fee) × units when the change exceeds tolerance."""
    delta = new_fee - ref_fee
    return delta * units if abs(delta) > tolerance else ZERO


def refund_without_return(
    refund_day: date,
    as_of: date,
    returned: bool,
    reimbursed: bool,
    amount: Decimal,
    policy_days: int = 45,
    lookback_days: int = 105,
):
    """CALC-070 (GV-095): refunded, not returned and not reimbursed once the policy window has
    passed and while the lookback window is open -> (candidate?, amount, deadline)."""
    deadline = refund_day + timedelta(days=lookback_days)
    open_ = refund_day + timedelta(days=policy_days) <= as_of <= deadline
    candidate = open_ and not returned and not reimbursed
    return candidate, (amount if candidate else ZERO), deadline


def lost_damaged(lost: int, damaged: int, found: int, reimbursed: int, unit_cogs: Decimal | None):
    """CALC-071 (GV-096): (lost + damaged − found − reimbursed) units at unit COGS."""
    units = max(lost + damaged - found - reimbursed, 0)
    return {"units": units, "value": None if unit_cogs is None else unit_cogs * units}
