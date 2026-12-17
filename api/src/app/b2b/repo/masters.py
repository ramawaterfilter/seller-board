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


# ---- price lists (F-M01) --------------------------------------------------------------------
def price_lists(conn, workspace) -> list[dict]:
    """Live price lists with their live items (tiers by product and minimum quantity)."""
    heads = [
        dict(r)
        for r in conn.execute(
            text("""SELECT l.id, l.legal_entity_id, e.name AS entity, l.code, l.name, l.currency, l.valid_from,
                       l.valid_to, l.revision,
                       (SELECT count(*) FROM b2b.customer c WHERE c.price_list_id = l.id) AS customers
                FROM b2b.price_list l JOIN ws.legal_entity e ON e.id = l.legal_entity_id
                WHERE l.workspace_id = :ws AND l.deleted_at IS NULL ORDER BY l.code"""),
            {"ws": workspace},
        ).mappings()
    ]
    items: dict = {}
    for r in conn.execute(
        text("""SELECT i.id, i.price_list_id, i.variant_id, v.variant_sku AS sku, i.min_qty, i.list_price,
                   i.currency, i.max_disc_pct, i.valid_from, i.valid_to
            FROM b2b.price_list_item i JOIN cost.product_variant v ON v.id = i.variant_id
            WHERE i.workspace_id = :ws AND i.deleted_at IS NULL
            ORDER BY v.variant_sku, i.min_qty, i.valid_from"""),
        {"ws": workspace},
    ).mappings():
        items.setdefault(r["price_list_id"], []).append(dict(r))
    return [h | {"items": items.get(h["id"], [])} for h in heads]


def live_price_list(conn, workspace, price_list_id, lock: bool = False):
    return (
        conn.execute(
            text(f"""SELECT * FROM b2b.price_list WHERE id = :id AND workspace_id = :ws
                     AND deleted_at IS NULL {"FOR UPDATE" if lock else ""}"""),
            {"id": price_list_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def insert_price_list(conn, workspace, user_id, body: dict):
    return conn.execute(
        text("""INSERT INTO b2b.price_list (workspace_id, legal_entity_id, code, name, currency, valid_from,
                valid_to, created_by)
           VALUES (:ws, :e, :code, :name, :cur, :vf, :vt, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "code": body["code"],
            "name": body["name"],
            "cur": body["currency"],
            "vf": body["valid_from"],
            "vt": body.get("valid_to"),
            "u": user_id,
        },
    ).scalar_one()


def update_price_list(conn, workspace, price_list_id, body: dict) -> None:
    conn.execute(
        text("""UPDATE b2b.price_list SET code = :code, name = :name, currency = :cur, valid_from = :vf,
                valid_to = :vt, updated_at = now(), revision = revision + 1
           WHERE id = :id AND workspace_id = :ws"""),
        {
            "id": price_list_id,
            "ws": workspace,
            "code": body["code"],
            "name": body["name"],
            "cur": body["currency"],
            "vf": body["valid_from"],
            "vt": body.get("valid_to"),
        },
    )


def soft_delete_price_list(conn, workspace, price_list_id) -> None:
    conn.execute(
        text("""UPDATE b2b.price_list SET deleted_at = now(), updated_at = now(), revision = revision + 1
                WHERE id = :id AND workspace_id = :ws"""),
        {"id": price_list_id, "ws": workspace},
    )


def replace_items(conn, workspace, price_list_id, currency: str, items: list[dict]) -> None:
    """Retire the live items (soft delete) and insert the new set in the list currency."""
    conn.execute(
        text("""UPDATE b2b.price_list_item SET deleted_at = now()
                WHERE price_list_id = :id AND workspace_id = :ws AND deleted_at IS NULL"""),
        {"id": price_list_id, "ws": workspace},
    )
    for it in items:
        conn.execute(
            text("""INSERT INTO b2b.price_list_item (workspace_id, price_list_id, variant_id, min_qty, list_price,
                    currency, max_disc_pct, valid_from, valid_to)
               VALUES (:ws, :pl, :v, :q, :p, :cur, :md, :vf, :vt)"""),
            {
                "ws": workspace,
                "pl": price_list_id,
                "v": it["variant_id"],
                "q": it["min_qty"],
                "p": it["list_price"],
                "cur": currency,
                "md": it["max_disc_pct"],
                "vf": it["valid_from"],
                "vt": it["valid_to"],
            },
        )


def quote(conn, workspace, price_list_id, variant_id, qty, day, currency: str):
    """The tier for a product and quantity on a date: list and item valid on the date, highest
    min_qty <= qty, then the latest valid_from. None when nothing applies."""
    return (
        conn.execute(
            text("""SELECT l.id AS price_list_id, l.code, l.name, i.list_price, i.currency, i.min_qty,
                       i.max_disc_pct
                FROM b2b.price_list_item i JOIN b2b.price_list l ON l.id = i.price_list_id
                WHERE l.id = :pl AND l.workspace_id = :ws AND l.deleted_at IS NULL AND NOT l.tax_inclusive
                  AND l.currency = :cur AND l.valid_from <= :d AND (l.valid_to IS NULL OR l.valid_to >= :d)
                  AND i.deleted_at IS NULL AND i.variant_id = :v AND i.min_qty <= :q
                  AND i.valid_from <= :d AND (i.valid_to IS NULL OR i.valid_to >= :d)
                ORDER BY i.min_qty DESC, i.valid_from DESC LIMIT 1"""),
            {
                "pl": price_list_id,
                "ws": workspace,
                "cur": currency,
                "d": day,
                "v": variant_id,
                "q": qty,
            },
        )
        .mappings()
        .first()
    )
