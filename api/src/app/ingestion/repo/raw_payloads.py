"""ing.raw_receipt + ing.raw_payload: the append-only raw store. A receipt claims the
idempotency key first (ON CONFLICT DO NOTHING), so a replayed page writes nothing."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


async def claim_receipt(session, params: dict):
    """-> raw id when the idempotency key is new, else None. Keys: ws, connector, idem, raw, now."""
    return (
        await session.execute(
            text("""
                INSERT INTO ing.raw_receipt(workspace_id,connector_id,idempotency_key,
                  raw_id,received_at)
                VALUES (:ws,:connector,:idem,:raw,:now) ON CONFLICT DO NOTHING RETURNING raw_id
            """),
            params,
        )
    ).scalar_one_or_none()


async def insert(session, params: dict) -> None:
    await session.execute(
        text("""
                INSERT INTO ing.raw_payload(id,workspace_id,connector_id,object_type,external_id,
                  external_version,idempotency_key,received_at,source_ts,content_hash,body)
                VALUES (:raw,:ws,:connector,:kind,:external,:version,:idem,:now,:stamp,:hash,:body)
            """).bindparams(bindparam("body", type_=JSONB)),
        params,
    )
