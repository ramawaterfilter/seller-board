# ruff: noqa: E501
"""b2b.customer: the customer master with its posted totals, inserts and revisioned updates."""

from sqlalchemy import text


def get(conn, workspace, customer_id):
    return (
        conn.execute(
            text("SELECT * FROM b2b.customer WHERE id = :id AND workspace_id = :ws"),
            {"id": customer_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def entity_of(conn, workspace, customer_id):
    return (
        conn.execute(
            text(
                "SELECT id, legal_entity_id, currency FROM b2b.customer WHERE id = :c AND workspace_id = :ws"
            ),
            {"c": customer_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def list_with_totals(conn, workspace):
    return conn.execute(
        text("""
        SELECT c.*, e.name AS entity, t.name AS territory, sp.display_name AS salesperson, pl.code AS price_list,
          (SELECT count(*) FROM b2b.invoice i WHERE i.customer_id = c.id AND i.status = 'posted') AS posted_invoices,
          (SELECT COALESCE(sum(i.grand_total), 0) FROM b2b.invoice i
             WHERE i.customer_id = c.id AND i.status = 'posted')
          - (SELECT COALESCE(sum(n.grand_total), 0) FROM b2b.credit_note n
             WHERE n.customer_id = c.id AND n.status = 'posted') AS billed_net,
          (SELECT max(i.doc_date) FROM b2b.invoice i WHERE i.customer_id = c.id AND i.status = 'posted') AS last_invoice
        FROM b2b.customer c JOIN ws.legal_entity e ON e.id = c.legal_entity_id
        LEFT JOIN b2b.territory t ON t.id = c.territory_id
        LEFT JOIN b2b.salesperson sp ON sp.id = c.salesperson_id
        LEFT JOIN b2b.price_list pl ON pl.id = c.price_list_id
        WHERE c.workspace_id = :ws ORDER BY c.customer_code"""),
        {"ws": workspace},
    ).mappings()


def insert(conn, workspace, entity_id, user_id, values: dict):
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    return (
        conn.execute(
            text(f"""INSERT INTO b2b.customer (workspace_id, legal_entity_id, created_by, {cols})
                 VALUES (:ws, :e, :u, {params}) RETURNING id, revision"""),
            {"ws": workspace, "e": entity_id, "u": user_id, **values},
        )
        .mappings()
        .one()
    )


def lock(conn, workspace, customer_id):
    return (
        conn.execute(
            text("SELECT * FROM b2b.customer WHERE id = :id AND workspace_id = :ws FOR UPDATE"),
            {"id": customer_id, "ws": workspace},
        )
        .mappings()
        .first()
    )


def update(conn, workspace, customer_id, merged: dict) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in merged)
    conn.execute(
        text(f"""UPDATE b2b.customer SET {sets},
                 credit_limit_currency = :limit_ccy,
                 updated_at = now(), revision = revision + 1
                 WHERE id = :id AND workspace_id = :ws"""),
        {
            "id": customer_id,
            "ws": workspace,
            **merged,
            "limit_ccy": None if merged["credit_limit"] is None else merged["currency"],
        },
    )


def active_codes(conn, workspace, entity_id=None) -> dict:
    """customer_code -> {id, legal_entity_id, state_code, place_of_supply_default} of the active
    customers (import), optionally of one entity."""
    return {r["customer_code"]: dict(r) for r in _active(conn, workspace, entity_id)}


def active_names(conn, workspace, entity_id) -> dict:
    """lower-cased legal / trade name -> customer_code of one entity's active customers (dealer sheet)."""
    out = {}
    for r in _active(conn, workspace, entity_id):
        for name in (r["legal_name"], r["trade_name"]):
            if name:
                out[name.strip().lower()] = r["customer_code"]
    return out


def _active(conn, workspace, entity_id):
    return conn.execute(
        text("""SELECT customer_code, id, legal_name, trade_name, legal_entity_id, state_code,
                       place_of_supply_default FROM b2b.customer
                WHERE workspace_id = :ws AND status = 'active'
                AND (CAST(:e AS uuid) IS NULL OR legal_entity_id = :e)"""),
        {"ws": workspace, "e": entity_id},
    ).mappings()
