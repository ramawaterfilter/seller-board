# ruff: noqa: E501
"""B2B form lookups and the territory, salesperson and document-series masters."""

from sqlalchemy import text


def lookups(conn, workspace) -> dict:
    """Everything the B2B forms need in one read."""

    def rows(sql):
        return [dict(r) for r in conn.execute(text(sql), {"ws": workspace}).mappings()]

    return {
        "entities": rows("""SELECT e.id, e.name, e.country, s.state_code,
                 (SELECT st.id FROM ws.store st WHERE st.legal_entity_id = e.id AND st.channel = 'b2b'
                    AND st.active ORDER BY st.created_at LIMIT 1) AS b2b_store_id
               FROM ws.legal_entity e LEFT JOIN tax.entity_setting s ON s.legal_entity_id = e.id
               WHERE e.workspace_id = :ws AND e.active ORDER BY e.name"""),
        "states": rows("SELECT code, name FROM tax.gst_state ORDER BY name"),
        "territories": rows("""SELECT id, legal_entity_id, code, name FROM b2b.territory
                               WHERE workspace_id = :ws ORDER BY code"""),
        "salespeople": rows("""SELECT id, legal_entity_id, code, display_name, territory_id
                               FROM b2b.salesperson WHERE workspace_id = :ws AND active ORDER BY code"""),
        "warehouses": rows(
            "SELECT id, code, name FROM inv.warehouse WHERE workspace_id = :ws ORDER BY code"
        ),
        "variants": rows("""SELECT v.id, v.variant_sku AS sku, p.title FROM cost.product_variant v
                            JOIN cost.product p ON p.id = v.product_id
                            WHERE v.workspace_id = :ws AND v.deleted_at IS NULL ORDER BY v.variant_sku"""),
        "series": rows("""SELECT s.id, s.legal_entity_id, e.name AS entity, s.fy, s.doc_type, s.prefix,
                            s.pad_width, s.next_no, s.numbering_mode, s.revision
                          FROM b2b.doc_series s JOIN ws.legal_entity e ON e.id = s.legal_entity_id
                          WHERE s.workspace_id = :ws ORDER BY s.fy DESC, s.doc_type"""),
    }


def insert_territory(conn, workspace, body: dict):
    return conn.execute(
        text("""INSERT INTO b2b.territory (workspace_id, legal_entity_id, code, name)
           VALUES (:ws, :e, :code, :name) RETURNING id"""),
        {"ws": workspace, "e": body["legal_entity_id"], "code": body["code"], "name": body["name"]},
    ).scalar_one()


def insert_salesperson(conn, workspace, body: dict):
    return conn.execute(
        text("""INSERT INTO b2b.salesperson (workspace_id, legal_entity_id, code, display_name, territory_id)
           VALUES (:ws, :e, :code, :name, :t) RETURNING id"""),
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "code": body["code"],
            "name": body["display_name"],
            "t": body.get("territory_id"),
        },
    ).scalar_one()


def insert_series(conn, workspace, user_id, body: dict):
    return conn.execute(
        text("""INSERT INTO b2b.doc_series (workspace_id, legal_entity_id, fy, doc_type, prefix, pad_width,
             numbering_mode, created_by)
           VALUES (:ws, :e, :fy, :t, :p, :w, :m, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "fy": body["fy"],
            "t": body["doc_type"],
            "p": body.get("prefix", ""),
            "w": body.get("pad_width", 5),
            "m": body.get("numbering_mode", "external"),
            "u": user_id,
        },
    ).scalar_one()
