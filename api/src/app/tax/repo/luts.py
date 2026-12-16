# ruff: noqa: E501
"""tax.lut: Letter of Undertaking references per legal entity and financial year."""

from sqlalchemy import text


def list_luts(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""SELECT l.id, l.legal_entity_id, e.name AS entity, l.fy, l.lut_ref, l.valid_from,
                    l.valid_to, l.revision FROM tax.lut l JOIN ws.legal_entity e ON e.id = l.legal_entity_id
                    WHERE l.workspace_id = :ws ORDER BY l.fy DESC"""),
            {"ws": workspace},
        ).mappings()
    ]


def insert(conn, workspace, user_id, body: dict, fy: str):
    return conn.execute(
        text("""INSERT INTO tax.lut (workspace_id, legal_entity_id, fy, lut_ref, valid_from,
                valid_to, created_by) VALUES (:ws, :e, :fy, :ref, :f, :t, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "fy": fy,
            "ref": body["lut_ref"],
            "f": body["valid_from"],
            "t": body["valid_to"],
            "u": user_id,
        },
    ).scalar_one()


def valid_on(conn, workspace, entity_id, day):
    return conn.execute(
        text("""SELECT id FROM tax.lut WHERE workspace_id = :ws AND legal_entity_id = :e
                AND valid_from <= :d AND valid_to >= :d"""),
        {"ws": workspace, "e": entity_id, "d": day},
    ).scalar_one_or_none()
