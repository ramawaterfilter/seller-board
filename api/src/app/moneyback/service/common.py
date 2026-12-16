"""Wire money and "today" shared by the Money Back services."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from app.moneyback.repo import candidates as repo
from app.profit.service import report

Q4 = Decimal("0.0001")


def money(v, currency):
    if v is None or currency is None:
        return None
    amount = format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
    return {"amount": amount, "currency": currency}


async def today(session, workspace) -> date:
    """Today in the workspace timezone (report.today_in, looked up at call time)."""
    return report.today_in(await repo.workspace_timezone(session, workspace))
