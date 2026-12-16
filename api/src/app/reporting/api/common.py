"""Permissions and wire helpers shared by the reporting routers. Reads need profit.read;
saving exports and schedules needs reports.schedule; cash entries and account mapping need
costing.write (CSRF, demo read-only and grants enforced by require_permission)."""

from decimal import Decimal

from fastapi.responses import Response

from app.platform.http.deps import require_permission

READ = require_permission("profit.read", product="*", market="*")
SCHEDULE = require_permission("reports.schedule", product="*", market="*")
FINANCE = require_permission("costing.write", product="*", market="*")
Q4 = Decimal("0.0001")


def money(v, currency):
    """Wire money: 4-dp string plus currency, or null (never a JSON number)."""
    return (
        None
        if v is None
        else {"amount": format(Decimal(v).quantize(Q4), "f"), "currency": currency}
    )


def download(content: bytes, ctype: str, name: str) -> Response:
    return Response(
        content,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
