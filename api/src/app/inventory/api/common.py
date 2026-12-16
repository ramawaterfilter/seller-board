"""Permissions and wire helpers shared by the inventory routers. Reads need profit.read,
changes inventory.write (CSRF, demo read-only and grants enforced by require_permission)."""

from decimal import ROUND_HALF_EVEN, Decimal

from app.platform.http.deps import require_permission

READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("inventory.write", product="*", market="*")
Q4 = Decimal("0.0001")


def money(v, currency):
    """Wire money: 4-dp string plus currency, or null (never a JSON number)."""
    if v is None:
        return None
    amount = format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
    return {"amount": amount, "currency": currency}


def num(v):
    return None if v is None else format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
