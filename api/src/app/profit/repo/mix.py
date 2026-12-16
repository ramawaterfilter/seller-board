"""SQL of the SCR-121 channel & entity mix (WP-36): intercompany B2B documents (only through
b2b.v_posted_sales_fact) and the currency_rate rows named in the FX lineage."""

from datetime import date

from sqlalchemy import text


def ic_docs(conn, workspace, store_ids, start: date, end: date) -> list[dict]:
    """Intercompany B2B documents in the period (b2b.v_posted_sales_fact only)."""
    rows = conn.execute(
        text("""
        SELECT f.doc_id, bool_or(f.doc_kind = 'credit_note') AS credit_note, min(f.day) AS day,
               f.legal_entity_id AS seller_id, se.name AS seller, be.name AS buyer
        FROM b2b.v_posted_sales_fact f
        JOIN ws.legal_entity se ON se.id = f.legal_entity_id
        JOIN ws.legal_entity be ON be.id = f.counterparty_legal_entity_id
        WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores) AND f.day BETWEEN :from AND :to
          AND f.counterparty_legal_entity_id IS NOT NULL
        GROUP BY f.doc_id, f.legal_entity_id, se.name, be.name
        ORDER BY 3, 1"""),
        {"ws": workspace, "stores": store_ids, "from": start, "to": end},
    ).mappings()
    return [dict(r) for r in rows]


def currency_rates(conn, ids: list[int]) -> list:
    return (
        conn.execute(
            text("""SELECT id, base, quote, rate, rate_date AS date, source FROM ws.currency_rate
                    WHERE id = ANY(:ids) ORDER BY base, quote, rate_date"""),
            {"ids": ids},
        )
        .mappings()
        .all()
    )
