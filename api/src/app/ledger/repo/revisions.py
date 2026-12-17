"""ledger.revision rows: every ledger write records one (revisions, never overwrites)."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


def next_id(conn) -> int:
    return conn.execute(text("SELECT nextval('ledger.revision_id_seq')")).scalar_one()


def insert(conn, params: dict) -> None:
    conn.execute(
        text("""
        INSERT INTO ledger.revision(id,workspace_id,entity_type,entity_id,revision_no,cause,
          raw_payload_id,diff,supersedes_revision_id)
        VALUES (:id,:ws,:type,:entity,:no,:cause,:raw,:diff,:supersedes)
        """).bindparams(bindparam("diff", type_=JSONB)),
        params,
    )


def count_for_spend_day(conn, entity_id) -> int:
    return conn.execute(
        text("""
        SELECT count(*) FROM ledger.revision WHERE entity_type='ad_spend_day' AND entity_id=:id"""),
        {"id": entity_id},
    ).scalar_one()


def count_for(conn, entity_type: str, entity_id) -> int:
    return conn.execute(
        text("SELECT count(*) FROM ledger.revision WHERE entity_type = :t AND entity_id = :id"),
        {"t": entity_type, "id": entity_id},
    ).scalar_one()
