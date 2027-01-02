# ruff: noqa: E501
"""B2B read model for profit (WP-31): only b2b.v_posted_sales_fact, never the B2B tables."""

from app.profit.repo.read import EFFECTIVE
from sqlalchemy import text


def b2b_aggregates(
    conn, workspace, stores, start, end, eliminate: bool, grain="variant"
) -> list[dict]:
    """Posted B2B documents (the only B2B source for profit: b2b.v_posted_sales_fact) per
    store / day / variant / kind, in the document's base currency (INR at the document rate for
    GST entities, CALC-099; the document currency for VAT_SELLER documents, CC-002), with
    period-method unit cost on the document date (CALC-096) in the batch's own currency
    (`cost_currency`; the book converts it, CALC-026). Region rows key on the place of supply (CALC-111). Sales to a group entity are eliminated in the
    consolidated view (CALC-101); in a single-entity view they are ordinary sales."""
    detail = {
        "variant": "CAST(NULL AS text)",
        "region": "f.region_key",  # CALC-111: place of supply (IN-KA) or EXPORT
        "order": "CAST(f.doc_id AS text)",
    }[grain]
    rows = (
        conn.execute(
            text(f"""
        SELECT f.store_id, f.day, ev.v AS variant_id, f.doc_kind, f.foc, {detail} AS detail,
               (f.return_condition = 'SELLABLE') AS sellable, f.base_currency AS currency,
               count(DISTINCT f.doc_id) AS docs, sum(f.qty) AS qty,
               sum(f.taxable * f.fx_rate) AS taxable, sum((f.cgst + f.sgst + f.igst + f.vat) * f.fx_rate) AS tax,
               sum(f.freight_borne * f.fx_rate) AS freight_borne,
               cb.currency AS cost_currency, sum(f.qty * cb.unit_cost) AS cost,
               count(*) FILTER (WHERE f.variant_id IS NOT NULL AND cb.unit_cost IS NULL) AS cost_missing
        FROM b2b.v_posted_sales_fact f
        CROSS JOIN LATERAL (SELECT {EFFECTIVE.format(ws="f.workspace_id", v="f.variant_id", day="f.day")} AS v OFFSET 0) ev
        LEFT JOIN LATERAL (
            SELECT b.unit_cost, b.currency FROM cost.cost_batch b
            WHERE b.workspace_id = f.workspace_id AND b.variant_id = ev.v
              AND (b.store_id IS NULL OR b.store_id = f.store_id) AND b.deleted_at IS NULL AND b.receipt_date <= f.day
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC LIMIT 1) cb ON f.variant_id IS NOT NULL
        WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores) AND f.day BETWEEN :from AND :to
          AND NOT (CAST(:elim AS boolean) AND f.counterparty_legal_entity_id IS NOT NULL)
        GROUP BY f.store_id, f.day, ev.v, f.doc_kind, f.foc, 6, 7, 8, cb.currency"""),
            {"ws": workspace, "stores": stores, "from": start, "to": end, "elim": eliminate},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def b2b_doc_counts(
    conn, workspace, stores, start, end, eliminate: bool, grain="variant"
) -> list[dict]:
    """Posted B2B invoices per store / day (the order count of the B2B channel)."""
    detail = {
        "variant": "CAST(NULL AS text)",
        "region": "f.region_key",  # CALC-111: place of supply (IN-KA) or EXPORT
        "order": "CAST(f.doc_id AS text)",
    }[grain]
    return [
        dict(r)
        for r in conn.execute(
            text(f"""SELECT f.store_id, f.day, {detail} AS detail, count(DISTINCT f.doc_id) AS orders
                FROM b2b.v_posted_sales_fact f
                WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores) AND f.day BETWEEN :from AND :to
                  AND f.doc_kind = 'invoice'
                  AND NOT (CAST(:elim AS boolean) AND f.counterparty_legal_entity_id IS NOT NULL)
                GROUP BY 1, 2, 3"""),
            {"ws": workspace, "stores": stores, "from": start, "to": end, "elim": eliminate},
        )
        .mappings()
        .all()
    ]


def first_day(conn, workspace, stores) -> object:
    return conn.execute(
        text(
            "SELECT min(day) FROM b2b.v_posted_sales_fact WHERE workspace_id = :ws AND store_id = ANY(:stores)"
        ),
        {"ws": workspace, "stores": stores},
    ).scalar_one()
