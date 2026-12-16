"""Transactional read / audited write helpers shared by the tax and b2b routers (WP-31)."""

from decimal import ROUND_HALF_EVEN, Decimal

from fastapi.encoders import jsonable_encoder

from app.platform.audit import append_audit
from app.platform.http.deps import database

AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"
Q4 = Decimal("0.0001")


def wire(value):
    """Decimals leave as strings (never JSON numbers); 4 dp except rates keep 6."""
    if isinstance(value, Decimal):
        exp = value.as_tuple().exponent
        q = Decimal("0.000001") if isinstance(exp, int) and exp == -6 else Q4
        return format(value.quantize(q, rounding=ROUND_HALF_EVEN), "f")
    if isinstance(value, dict):
        return {k: wire(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [wire(v) for v in value]
    return value


async def run_write(request, workspace, user, fn, action, entity_type, entity_id=None, after=None):
    async with database(request).transaction(workspace) as session:
        out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=action,
            trace_id=request.state.trace_id,
            entity_type=entity_type,
            entity_id=str(entity_id or (out or {}).get("id") or ""),
            after=jsonable_encoder(wire(after)) if after else None,
        )
    return wire(out)


async def run_read(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return wire(await session.run_sync(fn))
