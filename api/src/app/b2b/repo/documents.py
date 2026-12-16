"""Shared document SQL: row lock of an invoice / credit note and the DC-10 number series and
registry (b2b.doc_series, b2b.doc_number_registry)."""

from sqlalchemy import text

REGISTER = text("""INSERT INTO b2b.doc_number_registry (workspace_id, legal_entity_id, fy, doc_no,
                     doc_type, doc_id) VALUES (:ws, :e, :fy, :no, :t, :id)
                     ON CONFLICT DO NOTHING RETURNING doc_no""")


def lock(conn, workspace, table: str, doc_id):
    return (
        conn.execute(
            text(f"SELECT * FROM b2b.{table} WHERE id = :id AND workspace_id = :ws FOR UPDATE"),
            {"id": doc_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def lock_series(conn, workspace, entity, fy: str, doc_type: str):
    return (
        conn.execute(
            text("""SELECT * FROM b2b.doc_series WHERE workspace_id = :ws AND legal_entity_id = :e
                    AND fy = :fy AND doc_type = :t FOR UPDATE"""),
            {"ws": workspace, "e": entity, "fy": fy, "t": doc_type},
        )
        .mappings()
        .first()
    )


def register(conn, workspace, entity, fy: str, doc_type: str, doc_id, doc_no: str) -> bool:
    """Claim doc_no in the registry; False when it is already taken."""
    params = {"ws": workspace, "e": entity, "fy": fy, "t": doc_type, "id": doc_id}
    return conn.execute(REGISTER, params | {"no": doc_no}).first() is not None


def advance_series(conn, series_id, next_no: int) -> None:
    conn.execute(
        text("UPDATE b2b.doc_series SET next_no = :n, revision = revision + 1 WHERE id = :id"),
        {"n": next_no, "id": series_id},
    )
