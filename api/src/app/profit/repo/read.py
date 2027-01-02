"""Read model for profit reporting: ledger aggregates per store, store-local day and variant.

Synchronous (Connection/Session) so the async API calls it through AsyncSession.run_sync
and tests call it directly. Every query filters workspace_id and the caller's visible
stores; amounts stay in their source currency (FX happens in the service, Â§3.1).
ponytail: aggregates are computed on read; materialize profit.pnl_product_day (Â§3.3) when
volume makes this slow.
"""

from datetime import date
from uuid import UUID

from app.profit.repo.days import (  # noqa: F401 - re-exported to the other profit repos
    ANY_MERGE,
    EFFECTIVE,
    FEE_AFTER_CLOSE,
    FEE_DAY,
    LOCAL_DAY,
    ORDER_DAY,
    ORDER_LOCAL,
    ORDER_VARIANT,
    POSTED,
    REFUND_DAY,
    REFUND_LOCAL,
    REFUND_VARIANT,
    RESTATED_DAY,
    RESTATED_VARIANT,
    RETURN_DAY,
)
from sqlalchemy import text


def _rule(h: str, extra: str = "") -> str:
    """CALC-090 inclusion-rule match for order alias `h` (mirrors calcs.matching_rules).
    Rules are evaluated at projection; every order stays in the ledger and in raw."""
    return f"""EXISTS (SELECT 1 FROM cost.order_inclusion_rule x
        WHERE x.workspace_id = {h}.workspace_id AND x.deleted_at IS NULL {extra}
          AND (x.store_id IS NULL OR x.store_id = {h}.store_id)
          AND ((x.rule_type = 'status' AND x.value = {h}.status)
            OR (x.rule_type = 'channel'
                AND x.value = coalesce({h}.sales_channel_detail, {h}.channel))
            OR (x.rule_type = 'tag' AND x.value = ANY({h}.tags))))"""


# Applied courier rows: matched to an order and not on an invoice held for footing.
APPLIED = """c.workspace_id = {h}.workspace_id AND c.matched_order_id = {h}.id
          AND c.match_status IN ('matched', 'manual', 'disputed')
          AND NOT EXISTS (SELECT 1 FROM ing.courier_invoice i
                          WHERE i.id = c.courier_invoice_id AND i.footing_status = 'unbalanced')"""
# CALC-104: the courier reports the shipment returned to origin (status or RTO charge).
COURIER_RTO = f"""EXISTS (SELECT 1 FROM ing.courier_charge c
        WHERE {APPLIED.format(h="h")} AND (c.shipment_status = 'rto' OR c.rto_charge > 0))"""
RULE = _rule("h")
# CALC-100 override: a posted B2B invoice declared the source of truth for this channel order's
# reference (Shopify draft order / Amazon Business order) -> the channel order leaves sales.
B2B_DUPLICATE = """EXISTS (SELECT 1 FROM b2b.v_channel_order_exclusion bx
        WHERE bx.workspace_id = h.workspace_id AND bx.legal_entity_id = h.legal_entity_id
          AND bx.external_ref = upper(regexp_replace(h.external_reference, '\\s', '', 'g'))
          AND ((h.channel = 'shopify' AND h.sales_channel_detail = 'draft_orders')
               OR (h.channel = 'amazon' AND h.is_business_order)))"""
EXCLUDED = f"({RULE} OR {COURIER_RTO} OR {B2B_DUPLICATE})"  # sale, tax, COGS, refunds, orders leave
# Costs of an excluded order are dropped only when no matching rule retains them; RTO
# orders always keep theirs.
COSTS_DROPPED = f"({RULE} AND NOT {_rule('h', 'AND x.retain_costs')} AND NOT {COURIER_RTO})"
RTO = f"({_rule('h', 'AND x.treat_as_rto')} OR {COURIER_RTO})"  # sale out, return leg kept
# A refund line that moves no money on a free (zero-priced) order line is Shopify recording the
# removal of a free item (gift, subscription placeholder; restock NO_RESTOCK), not a return: it
# stays in the ledger but is not a returned unit (CALC-053 % refunds, CALC-077, CALC-009).
# Needs order line alias `l`; a paid item returned with no money (exchange) still counts.
FREE_ITEM_REMOVAL = (
    "(r.refunded_amount = 0 AND r.refunded_tax = 0 AND r.refunded_shipping = 0"
    " AND coalesce(l.item_price, 0) = 0)"
)
# Units of a free line that were taken off the order never shipped: they leave units sold and
# COGS as well (CALC-005, CALC-009); the line itself stays in the ledger.
SHIPPED_QTY = f"""greatest(l.qty_ordered - (SELECT coalesce(sum(r.qty), 0)
    FROM ledger.refund_event r WHERE r.order_line_id = l.id AND {FREE_ITEM_REMOVAL}), 0)"""


def visible_stores(conn, workspace: UUID, user: UUID) -> list[dict]:
    """Active stores the user may read profit for (function profit.read, market scope matching
    the store market or its legal entity country). Product-scoped grants see nothing until
    product filtering exists (fail closed)."""
    rows = (
        conn.execute(
            text("""
        SELECT s.id, s.name, s.market, s.currency, s.timezone, s.tax_basis, s.channel,
               s.shipping_policy,
               s.legal_entity_id, le.name AS entity_name, c.kind AS channel_kind
        FROM ws.store s
        LEFT JOIN ws.legal_entity le ON le.id = s.legal_entity_id
        JOIN ws.channel c ON c.code = s.channel
        WHERE s.workspace_id = :ws AND s.active
          AND EXISTS (
            SELECT 1 FROM ws.permission_scope p JOIN ws."user" u ON u.id = p.user_id
            WHERE p.user_id = :user AND p.workspace_id = :ws AND u.status = 'active'
              AND p.function_code IN ('*', 'profit.read') AND p.product_scope = '*'
              AND p.market_scope IN ('*', 'market:' || s.market,
                'country:' || coalesce(le.country, ''))
              AND (p.expires_at IS NULL OR p.expires_at > now()))
        ORDER BY s.name"""),
            {"ws": workspace, "user": user},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def workspace_settings(conn, workspace: UUID) -> dict:
    return dict(
        conn.execute(
            text("SELECT reporting_currency, timezone FROM ws.workspace WHERE id = :ws"),
            {"ws": workspace},
        )
        .mappings()
        .one()
    )


def rates(conn, workspace: UUID) -> list[dict]:
    rows = (
        conn.execute(
            text("""
        SELECT id, base, quote, rate_date, rate, workspace_id IS NOT NULL AS own
        FROM ws.currency_rate WHERE workspace_id = :ws OR workspace_id IS NULL
        ORDER BY rate_date"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def first_order_day(conn, workspace: UUID, stores: list[UUID]) -> date | None:
    return conn.execute(
        text(f"""
        SELECT min({LOCAL_DAY.format(ts="h.order_ts")}) FROM ledger.order_header h
        JOIN ws.store s ON s.id = h.store_id
        WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores)"""),
        {"ws": workspace, "stores": stores},
    ).scalar_one()


def region_sql(h: str = "h") -> str:
    """CALC-111 region key: ship-to country + region as supplied (IN-KA, GB-ENG, US-CA), the
    country alone when no region was supplied, UNKNOWN when neither; NULL when the row has no
    order (store-level). The store, currency or entity never stand in for a destination."""
    return f"""CASE WHEN {h}.id IS NULL THEN NULL WHEN {h}.ship_country IS NULL THEN 'UNKNOWN'
        WHEN {h}.ship_region IS NULL THEN {h}.ship_country
        ELSE {h}.ship_country || '-' || {h}.ship_region END"""


# Extra grouping key per grain: none (product views), region (SCR-014) or order (SCR-017).
DETAIL = {"variant": "CAST(NULL AS text)", "region": region_sql(), "order": "CAST(h.id AS text)"}


def _rows(conn, sql: str, workspace: UUID, stores: list[UUID], start: date, end: date):
    params = {"ws": workspace, "stores": stores, "from": start, "to": end}
    return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]


def line_aggregates(conn, workspace, stores, start, end, grain="variant") -> list[dict]:
    """Sales lines per store/day/variant with period-method COGS (CALC-005): the latest batch
    received on or before the order's local date, store-specific before multi-channel."""
    day, local = ORDER_DAY, ORDER_LOCAL
    return _rows(
        conn,
        f"""
        WITH lines AS (
          SELECT h.store_id, {day} AS day, ev.v AS variant_id, l.channel_sku, h.id AS order_id,
            {DETAIL[grain]} AS detail,
            l.currency,
                 {SHIPPED_QTY} AS qty, l.item_price, l.promo_discount, l.shipping_price,
                 l.item_tax + l.shipping_tax AS tax, cb.unit_cost, cb.currency AS cogs_currency
          FROM ledger.order_header h
          JOIN ledger.order_line l ON l.order_id = h.id
          JOIN ws.store s ON s.id = h.store_id
          CROSS JOIN LATERAL (SELECT {ORDER_VARIANT} AS v OFFSET 0) ev
          LEFT JOIN LATERAL (
            SELECT b.unit_cost, b.currency FROM cost.cost_batch b
            WHERE b.workspace_id = h.workspace_id AND b.variant_id = ev.v
              AND (b.store_id IS NULL OR b.store_id = h.store_id) AND b.deleted_at IS NULL
              AND b.receipt_date <= {local}
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC
            LIMIT 1) cb ON true
          WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
            AND NOT {EXCLUDED}
          UNION ALL  -- REQ-174: restatements of closed-month orders, as signed differences;
                     -- they add no order (order_id NULL) and cost at the order's own day
          SELECT h.store_id, {RESTATED_DAY}, ev.v, d.channel_sku, NULL::uuid,
            {DETAIL[grain]}, d.currency, d.qty, d.item_price, d.promo_discount,
            d.shipping_price, d.item_tax + d.shipping_tax, cb.unit_cost, cb.currency
          FROM ledger.order_restatement d
          JOIN ledger.order_header h ON h.id = d.order_id
          JOIN ws.store s ON s.id = h.store_id
          CROSS JOIN LATERAL (SELECT {RESTATED_VARIANT} AS v OFFSET 0) ev
          LEFT JOIN LATERAL (
            SELECT b.unit_cost, b.currency FROM cost.cost_batch b
            WHERE b.workspace_id = h.workspace_id AND b.variant_id = ev.v
              AND (b.store_id IS NULL OR b.store_id = h.store_id) AND b.deleted_at IS NULL
              AND b.receipt_date <= {local}
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC
            LIMIT 1) cb ON true
          WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores)
            AND {RESTATED_DAY} BETWEEN :from AND :to AND NOT {EXCLUDED})
        SELECT store_id, day, variant_id, detail, currency, min(channel_sku) AS channel_sku,
               cogs_currency,
               count(DISTINCT order_id) AS orders, sum(qty) AS units, sum(item_price) AS gross,
               sum(promo_discount) AS promo, sum(shipping_price) AS shipping, sum(tax) AS tax,
               sum(qty * unit_cost) AS cogs,
                 count(*) FILTER (WHERE unit_cost IS NULL AND qty <> 0) AS cogs_missing
        FROM lines GROUP BY store_id, day, variant_id, detail, currency, cogs_currency""",
        workspace,
        stores,
        start,
        end,
    )


def order_counts(conn, workspace, stores, start, end, grain="variant") -> list[dict]:
    day = ORDER_DAY
    return _rows(
        conn,
        f"""
        SELECT h.store_id, {day} AS day, {DETAIL[grain]} AS detail, count(*) AS orders
        FROM ledger.order_header h
        JOIN ws.store s ON s.id = h.store_id
        WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND NOT {EXCLUDED}
        GROUP BY h.store_id, {day}, 3""",
        workspace,
        stores,
        start,
        end,
    )


def refund_aggregates(conn, workspace, stores, start, end, grain="variant") -> list[dict]:
    """Refunds per store / booking day / variant. CALC-082: booked on the refund date or, by store
    setting, the order date. CALC-009: COGS restored at the unit cost used at the sale (order
    date) - in full for a sellable (restocked) return or under 'zero_for_all', otherwise only
    the product's recovery percentage; an unknown unit cost leaves the restoration unknown."""
    refund_day = LOCAL_DAY.format(ts="r.posted_ts")
    order_day = ORDER_LOCAL
    day = REFUND_DAY
    return _rows(
        conn,
        f"""
        SELECT r.store_id, {day} AS day, ev.v AS variant_id, {DETAIL[grain]} AS detail, r.currency,
          sum(r.refunded_amount + r.refunded_shipping) AS refunded,
          sum(r.refunded_tax) AS refunded_tax, sum(r.qty) AS qty,
          coalesce(sum(r.qty) FILTER (WHERE r.return_condition = 'SELLABLE'), 0) AS sellable,
          sum(r.qty * cb.unit_cost * CASE
                WHEN s.refunded_cogs_policy = 'zero_for_all'
                  OR r.return_condition = 'SELLABLE' THEN 1
                ELSE coalesce(p.unsellable_recovery_pct, 0) END) AS cogs_restored,
          min(cb.currency) AS cogs_currency,
          count(*) FILTER (WHERE r.qty > 0 AND l.variant_id IS NOT NULL
                           AND cb.unit_cost IS NULL) AS cogs_unknown
        FROM ledger.refund_event r JOIN ws.store s ON s.id = r.store_id
        LEFT JOIN ledger.order_line l ON l.id = r.order_line_id
        LEFT JOIN ledger.order_header h ON h.id = r.order_id
        CROSS JOIN LATERAL (SELECT {REFUND_VARIANT} AS v OFFSET 0) ev
        LEFT JOIN cost.product_variant v ON v.id = ev.v
        LEFT JOIN cost.product p ON p.id = v.product_id
        LEFT JOIN LATERAL (
            SELECT b.unit_cost, b.currency FROM cost.cost_batch b
            WHERE b.workspace_id = r.workspace_id AND b.variant_id = ev.v
              AND (b.store_id IS NULL OR b.store_id = r.store_id) AND b.deleted_at IS NULL
              AND b.receipt_date <= coalesce({order_day}, {refund_day})
            ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC
            LIMIT 1) cb ON true
        WHERE r.workspace_id = :ws AND r.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND NOT {EXCLUDED} AND NOT {FREE_ITEM_REMOVAL}
        GROUP BY r.store_id, {day}, ev.v, 4, r.currency""",
        workspace,
        stores,
        start,
        end,
    )


def fee_aggregates(conn, workspace, stores, start, end, grain="variant") -> list[dict]:
    day = FEE_DAY
    return _rows(
        conn,
        f"""
        SELECT f.store_id, {day} AS day, {DETAIL[grain]} AS detail, f.currency, coalesce(t.pnl_line,
          'unclassified') AS pnl_line,
               sum(f.amount) AS amount
        FROM ledger.fee_event f JOIN ws.store s ON s.id = f.store_id
        LEFT JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id
        LEFT JOIN ledger.order_header h ON h.id = f.order_id
        WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND NOT {COSTS_DROPPED}
        GROUP BY f.store_id, {day}, 3, f.currency, coalesce(t.pnl_line, 'unclassified')""",
        workspace,
        stores,
        start,
        end,
    )


def spend_aggregates(conn, workspace, stores, start, end) -> list[dict]:
    """Ad spend per store x day (CALC-079): a day with settlement-fed spend counts that alone;
    other accounts' rows that day are a memo (flag AD_SPEND_MEMO). ponytail: per store x day,
    not per platform."""
    return _rows(
        conn,
        """
        SELECT store_id, day, currency, coalesce(sum(spend) FILTER (WHERE NOT memo), 0) AS spend,
          bool_or(source = 'csv_upload' AND spend > 0 AND NOT memo) AS estimate,
          bool_or(memo) AS memo
        FROM (
          SELECT d.store_id, d.day, d.currency, d.spend, d.source,
                 (a.spend_source <> 'settlement' AND d.spend > 0 AND EXISTS (
                    SELECT 1 FROM ads.ad_spend_day o
                    JOIN ads.ad_account oa ON oa.id = o.ad_account_id
                    WHERE o.workspace_id = d.workspace_id AND o.store_id = d.store_id
                      AND o.day = d.day AND oa.spend_source = 'settlement' AND o.spend > 0)) AS memo
          FROM ads.ad_spend_day d JOIN ads.ad_account a ON a.id = d.ad_account_id
          WHERE d.workspace_id = :ws AND d.store_id = ANY(:stores) AND d.day BETWEEN :from AND :to
        ) x
        GROUP BY store_id, day, currency""",
        workspace,
        stores,
        start,
        end,
    )


def variant_labels(conn, workspace: UUID) -> dict[UUID, dict]:
    rows = (
        conn.execute(
            text("""
        SELECT v.id, v.variant_sku, p.title FROM cost.product_variant v
        JOIN cost.product p ON p.id = v.product_id WHERE v.workspace_id = :ws"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )
    return {r["id"]: {"sku": r["variant_sku"], "title": r["title"]} for r in rows}


def data_as_of(conn, workspace: UUID, stores: list[UUID]):
    """Latest raw record received for the stores' connectors (freshness, Â§6.1)."""
    return conn.execute(
        text("""
        SELECT max((SELECT max(r.received_at) FROM ing.raw_payload r
                    WHERE r.connector_id = c.id AND r.workspace_id = :ws))
        FROM ing.connector c
        WHERE c.workspace_id = :ws AND c.store_id = ANY(:stores)"""),
        {"ws": workspace, "stores": stores},
    ).scalar_one()


def expenses(conn, workspace: UUID, start: date, end: date) -> list[dict]:
    """Live expenses overlapping [start, end] (cost.expense, WP-10)."""
    rows = (
        conn.execute(
            text("""
        SELECT id, store_id, kind, name, amount, currency, frequency, calc_basis, rate,
               show_under_advertising, starts_on, ends_on
        FROM cost.expense
        WHERE workspace_id = :ws AND deleted_at IS NULL AND starts_on <= :to
          AND (ends_on IS NULL OR ends_on >= :from)"""),
            {"ws": workspace, "from": start, "to": end},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def daily_store_sales(conn, workspace: UUID, start: date, end: date) -> list[dict]:
    """Gross sales per active store and local day (all stores, regardless of the caller's
    scope) used only as allocation weights for workspace-wide expenses (CALC-023)."""
    day = ORDER_DAY
    return [
        dict(r)
        for r in conn.execute(
            text(f"""
        SELECT h.store_id, {day} AS day, l.currency,
               sum(l.item_price - l.promo_discount + l.shipping_price) AS sales
        FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
        JOIN ws.store s ON s.id = h.store_id
        WHERE h.workspace_id = :ws AND s.active AND {day} BETWEEN :from AND :to
          AND NOT {EXCLUDED}
        GROUP BY h.store_id, {day}, l.currency"""),
            {"ws": workspace, "from": start, "to": end},
        )
        .mappings()
        .all()
    ]


def active_store_ids(conn, workspace: UUID) -> list[UUID]:
    return list(
        conn.execute(
            text("SELECT id FROM ws.store WHERE workspace_id = :ws AND active ORDER BY id"),
            {"ws": workspace},
        ).scalars()
    )


def fulfilment_profiles(conn, workspace: UUID) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
        SELECT id, store_id, variant_id, kind, currency, cost_per_unit, per_order, per_item,
               first_x, first_x_rate, starts_on, ends_on
        FROM cost.fulfilment_profile WHERE workspace_id = :ws AND deleted_at IS NULL"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    ]


def payment_fee_rules(conn, workspace: UUID) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
        SELECT id, store_id, payment_method, gateway, mode, platform_pct, gateway_pct, fixed_fee,
               currency, starts_on, ends_on
        FROM cost.payment_fee_rule WHERE workspace_id = :ws AND deleted_at IS NULL"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    ]


def order_cost_lines(conn, workspace, stores, start, end) -> list[dict]:
    """Order lines with what per-order cost estimates need (CALC-020/021/022)."""
    day = ORDER_DAY
    return _rows(
        conn,
        f"""
        SELECT h.id AS order_id, h.store_id, {day} AS day, h.payment_method, h.payment_gateway,
               h.order_total, h.currency, {ORDER_VARIANT} AS variant_id, {SHIPPED_QTY} AS qty,
               EXISTS (SELECT 1 FROM ledger.fee_event f
                       JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id
                       WHERE f.workspace_id = h.workspace_id AND f.order_id = h.id
                         AND t.pnl_line = 'payment_fee'
                         AND NOT {FEE_AFTER_CLOSE.format(f="f")}) AS has_actual_payment_fee,
               {RTO} AS rto, h.ship_country, h.ship_region
        FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
        JOIN ws.store s ON s.id = h.store_id
        WHERE h.workspace_id = :ws AND h.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND NOT {COSTS_DROPPED}
        ORDER BY h.id""",
        workspace,
        stores,
        start,
        end,
    )


def return_cost_profiles(conn, workspace: UUID) -> list[dict]:
    rows = [
        dict(r)
        for r in conn.execute(
            text("""
        SELECT p.id, p.store_id, p.currency, p.return_ship_per_item, p.proc_per_package,
               p.proc_per_item, p.starts_on, p.ends_on,
               coalesce(jsonb_object_agg(x.country, x.amount::text)
                        FILTER (WHERE x.id IS NOT NULL), '{}') AS surcharges
        FROM cost.return_cost_profile p
        LEFT JOIN cost.return_surcharge x ON x.profile_id = p.id
        WHERE p.workspace_id = :ws AND p.deleted_at IS NULL GROUP BY p.id"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    ]
    return rows


def return_lines(conn, workspace, stores, start, end) -> list[dict]:
    """Physical returns per order and posted day (CALC-077): returned items and packages
    (distinct refunds), net of reversed refunds (an undone upload batch posts the negated
    refund: the order's returned units go back to zero and no return is costed); RTO orders
    are costed through the RTO path instead."""
    day = RETURN_DAY
    return _rows(
        conn,
        f"""
        SELECT r.order_id, r.store_id, {day} AS day, h.ship_country, h.ship_region,
               sum(r.qty) AS items,
               greatest(1, count(DISTINCT r.external_refund_id) FILTER (WHERE r.qty > 0)
                           - count(DISTINCT r.external_refund_id) FILTER (WHERE r.qty < 0))
                 AS packages
        FROM ledger.refund_event r JOIN ledger.order_header h ON h.id = r.order_id
        JOIN ws.store s ON s.id = r.store_id
        LEFT JOIN ledger.order_line l ON l.id = r.order_line_id
        WHERE r.workspace_id = :ws AND r.store_id = ANY(:stores) AND {day} BETWEEN :from AND :to
          AND r.qty <> 0 AND r.return_condition IN ('SELLABLE', 'UNSELLABLE', 'PENDING')
          AND NOT {COSTS_DROPPED} AND NOT {RTO} AND NOT {FREE_ITEM_REMOVAL}
        GROUP BY r.order_id, r.store_id, {day}, h.ship_country, h.ship_region
        HAVING sum(r.qty) > 0""",
        workspace,
        stores,
        start,
        end,
    )


def courier_actuals(conn, workspace, stores, start, end, presence=False) -> list[dict]:
    """CALC-105 actual courier components per matched order and currency (positive costs).
    Shipping = forward + COD + other; returns = return + RTO. GST on charges is input tax,
    treated as recoverable until the entity setting exists (F2). Only orders the book can touch:
    posted in [start, end], or with a return posted there (its estimate is skipped for the
    actual). presence=True: one row per store - does any of its orders carry either component?"""
    day = ORDER_DAY
    window = f"""AND ({day} BETWEEN :from AND :to OR EXISTS (SELECT 1 FROM ledger.refund_event r
              WHERE r.order_id = h.id AND {RETURN_DAY} BETWEEN :from AND :to))"""
    grouped = f"""
        SELECT h.id AS order_id, h.store_id, {"NULL::date" if presence else day} AS day,
               h.ship_country, h.ship_region, c.currency,
               sum(c.forward_charge + c.cod_charge + c.other_charge) AS shipping,
               sum(c.return_charge + c.rto_charge) AS returns
        FROM ing.courier_charge c
        JOIN ledger.order_header h ON h.id = c.matched_order_id
        JOIN ws.store s ON s.id = h.store_id
        WHERE {APPLIED.format(h="h")} AND h.workspace_id = :ws AND h.store_id = ANY(:stores)
          AND NOT {COSTS_DROPPED} {"" if presence else window}
        GROUP BY 1, 2, 3, 4, 5, 6"""
    if presence:
        grouped = f"""SELECT store_id, bool_or(shipping <> 0) AS shipping,
                             bool_or(returns <> 0) AS returns FROM ({grouped}) g GROUP BY 1"""
    params = {"ws": workspace, "stores": stores, "from": start, "to": end}
    return [dict(r) for r in conn.execute(text(grouped), params).mappings().all()]


def courier_unallocated(conn, workspace, stores, start, end) -> list[dict]:
    """Unmatched / ambiguous courier cost (and disputed rows without an order) on the upload
    store's invoice-date day: never dropped (spec Â§3.8 step 4, like GV-011)."""
    return _rows(
        conn,
        """
        SELECT c.store_id, c.invoice_date AS day, c.currency,
               sum(c.forward_charge + c.return_charge + c.cod_charge + c.rto_charge
                   + c.other_charge) AS amount
        FROM ing.courier_charge c
        WHERE c.workspace_id = :ws AND c.store_id = ANY(:stores)
          AND c.invoice_date BETWEEN :from AND :to AND c.matched_order_id IS NULL
          AND c.match_status IN ('unmatched', 'ambiguous', 'disputed')
          AND NOT EXISTS (SELECT 1 FROM ing.courier_invoice i
                          WHERE i.id = c.courier_invoice_id AND i.footing_status = 'unbalanced')
        GROUP BY c.store_id, c.invoice_date, c.currency""",
        workspace,
        stores,
        start,
        end,
    )


def courier_held(conn, workspace, stores, start, end) -> list[dict]:
    """Invoices held for footing (COURIER_INVOICE_UNBALANCED): their rows are not applied."""
    return _rows(
        conn,
        """
        SELECT store_id, invoice_date AS day FROM ing.courier_invoice
        WHERE workspace_id = :ws AND store_id = ANY(:stores) AND footing_status = 'unbalanced'
          AND invoice_date BETWEEN :from AND :to""",
        workspace,
        stores,
        start,
        end,
    )


def order_headers(conn, workspace, order_ids: list) -> dict:
    """Display facts for order rows (SCR-017): reference, local time, status, channel, store,
    destination and the products on it. Hashed customer ids only; never names or addresses."""
    rows = (
        conn.execute(
            text(f"""
        SELECT h.id, h.external_order_id, h.order_name, h.order_ts, s.timezone, h.status,
               h.payment_method,
               h.sales_channel_detail, h.channel, h.store_id, h.ship_country, h.ship_region,
               h.tags, array_agg(DISTINCT {ORDER_VARIANT}) FILTER (WHERE l.variant_id IS NOT NULL)
                 AS variants,
               array_agg(DISTINCT l.channel_sku) AS skus
        FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
        JOIN ledger.order_line l ON l.order_id = h.id
        WHERE h.workspace_id = :ws AND h.id = ANY(:ids)
        GROUP BY h.id, s.timezone"""),
            {"ws": workspace, "ids": order_ids},
        )
        .mappings()
        .all()
    )
    return {str(r["id"]): dict(r) for r in rows}
