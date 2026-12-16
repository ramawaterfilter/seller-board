"""ing.raw_receipt / ing.raw_payload appends (spec §4.1): the receipt claims the content-hash
idempotency key first; the payload is written only when the claim succeeds."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


def claim_receipt(conn, params: dict):
    return conn.execute(
        text("""
        INSERT INTO ing.raw_receipt(workspace_id,connector_id,idempotency_key,raw_id,received_at)
        VALUES (:ws,:connector,:idem,:raw,:now) ON CONFLICT DO NOTHING RETURNING raw_id"""),
        params,
    ).scalar_one_or_none()


def insert_payload(conn, params: dict) -> None:
    conn.execute(
        text("""
        INSERT INTO ing.raw_payload(id,workspace_id,connector_id,source_system,object_type,
          external_id,external_version,idempotency_key,received_at,source_ts,content_hash,body)
        VALUES (:raw,:ws,:connector,'synthetic',:kind,:ext,:version,:idem,:now,:ts,:hash,:body)
        """).bindparams(bindparam("body", type_=JSONB)),
        params,
    )
