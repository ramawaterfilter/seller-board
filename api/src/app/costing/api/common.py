"""Permissions and wire helpers shared by the costing routers. Reads need costing.read, writes
costing.write (CSRF, demo read-only and grants enforced by require_permission)."""

from decimal import Decimal

from app.platform.http.deps import require_permission

READ = require_permission("costing.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")


def money(amount, currency):
    """Wire money: 4-dp string plus currency, or null (never a JSON number)."""
    return (
        None
        if amount is None
        else {
            "amount": format(Decimal(amount).quantize(Decimal("0.0001")), "f"),
            "currency": currency,
        }
    )


def rate(value) -> str:
    """Wire rate (fraction 0..1): 6-dp string."""
    return format(Decimal(value).quantize(Decimal("0.000001")), "f")
