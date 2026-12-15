"""SCR-130 data freshness & completeness bar (F-B14, REQ-081, WP-34). Read-only.

Checks are computed from the same scope and period as the profit dashboard (one profit book
per request) plus a few counts the book does not carry (fee events, courier rows, ad
account-days, unmapped Shopify locations). Only checks with an issue are returned; missing
money is None (never 0) and amounts are P&L-signed (costs negative) in the reporting currency.
Source freshness reuses the SCR-114 rule (CALC-013, 24 h default); MISSING sources are listed
but are not an issue (a store with no data yet is not an error).
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.platform.diagnostics import STORE_SOURCES, _source
from app.profit.domain import calcs
from app.profit.service import report

MAX_AGE_HOURS = Decimal(24)
SEVERITY = {"error": 0, "warning": 1, "info": 2}
# code -> (label, severity, fix screen). Courier matching lives on SCR-033 (Courier tab);
# reporting currency / FX policy on SCR-101; Shopify connections (locations) on SCR-100.
CHECKS = {
    "FX_MISSING": ("FX rate missing", "error", "SCR-101"),
    "COGS_MISSING": ("Missing COGS", "warning", "SCR-020"),
    "SHIPPING_ESTIMATED": ("Estimated shipping", "warning", "SCR-033"),
    "UNCLASSIFIED_FEE": ("Unclassified fees", "warning", "SCR-032"),
    "COURIER_UNMATCHED": ("Unmatched courier charges", "warning", "SCR-033"),
    "UNMAPPED_LOCATION": ("Unmapped locations", "warning", "SCR-100"),
    "SOURCE_STALE": ("Stale source", "warning", "SCR-114"),
    "PAYMENT_FEE_ESTIMATED": ("Estimated payment fees", "info", "SCR-135"),
    "AD_SPEND_ESTIMATE": ("Estimated ad spend", "info", "SCR-100"),
}
SOURCE_LABEL = {
    "orders": "Orders",
    "fees": "Fees",
    "ad_spend": "Ad spend",
    "connector": "Connector sync",
}


def _check(code, count, detail, amount=None, share=None, source=None) -> dict:
    label, severity, screen = CHECKS[code]
    return {
        "code": code,
        "label": label,
        "severity": severity,
        "count": count,
        "amount": amount,
        "share": share,
        "detail": detail,
        "screen": screen,
        "source": source,
    }


def _sum(cells, attr: str) -> Decimal:
    return sum((getattr(c.c, attr) for c in cells), Decimal(0))


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _counts(conn, workspace, ids, start: date, end: date) -> dict:
    """Counts the book does not carry. Day boundaries follow the profit read model."""
    params = {"ws": workspace, "stores": ids, "from": start, "to": end}
    # ponytail: ignores inclusion rules that drop an excluded order's fees (the amount, from
    # the book, does not); count via the profit read model if that gap ever matters.
    fees = conn.execute(
        text("""
        SELECT count(*) FROM ledger.fee_event f
        JOIN ws.store s ON s.id = f.store_id
        LEFT JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id
        WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores)
          AND (f.posted_ts AT TIME ZONE s.timezone)::date BETWEEN :from AND :to
          AND coalesce(t.pnl_line, 'unclassified') = 'unclassified'"""),
        params,
    ).scalar_one()
    courier = conn.execute(  # the rows report.add_courier_unallocated keeps in totals
        text("""
        SELECT count(*) FROM ing.courier_charge c
        WHERE c.workspace_id = :ws AND c.store_id = ANY(:stores)
          AND c.invoice_date BETWEEN :from AND :to AND c.matched_order_id IS NULL
          AND c.match_status IN ('unmatched', 'ambiguous', 'disputed')
          AND NOT EXISTS (SELECT 1 FROM ing.courier_invoice i WHERE i.id = c.courier_invoice_id
                          AND i.footing_status = 'unbalanced')"""),
        params,
    ).scalar_one()
    ad_days = conn.execute(
        text("""
        SELECT count(DISTINCT (ad_account_id, day)) FROM ads.ad_spend_day
        WHERE workspace_id = :ws AND store_id = ANY(:stores) AND day BETWEEN :from AND :to
          AND source = 'csv_upload'"""),
        params,
    ).scalar_one()
    # Current state, not period-bound: latest inventory level per Shopify object whose
    # location has no inv.location_map row (shopify_normalize skips those levels).
    locations = conn.execute(
        text("""
        SELECT count(DISTINCT l.body->'location'->>'name') FROM (
          SELECT DISTINCT ON (r.connector_id, r.external_id) r.workspace_id, r.body
          FROM ing.raw_payload r JOIN ing.connector c ON c.id = r.connector_id
          WHERE r.workspace_id = :ws AND c.store_id = ANY(:stores)
            AND r.object_type = 'inventory_level'
          ORDER BY r.connector_id, r.external_id, r.received_at DESC) l
        WHERE NOT EXISTS (SELECT 1 FROM inv.location_map m
          WHERE m.workspace_id = l.workspace_id AND m.source = 'shopify_location'
            AND m.location = l.body->'location'->>'name')"""),
        params,
    ).scalar_one()
    return {"fees": fees, "courier": courier, "ad_days": ad_days, "locations": locations}


def sources(conn, workspace, ids) -> list[dict]:
    """SCR-114 store sources (same SQL and CALC-013 rule as diagnostics), scoped stores only."""
    rows = conn.execute(
        text("""
        SELECT now() AS as_of, s.id AS store_id, s.name AS store_name,
          (SELECT max(o.order_ts) FROM ledger.order_header o
            WHERE o.workspace_id = s.workspace_id AND o.store_id = s.id) AS orders,
          (SELECT max(f.posted_ts) FROM ledger.fee_event f
            WHERE f.workspace_id = s.workspace_id AND f.store_id = s.id) AS fees,
          (SELECT (max(a.day) + 1)::timestamp AT TIME ZONE s.timezone
             FROM ads.ad_spend_day a
            WHERE a.workspace_id = s.workspace_id AND a.store_id = s.id) AS ad_spend,
          (SELECT max(c.last_success_at) FROM ing.connector c
            WHERE c.workspace_id = s.workspace_id AND c.store_id = s.id) AS connector
        FROM ws.store s WHERE s.workspace_id = :ws AND s.id = ANY(:stores) ORDER BY s.name"""),
        {"ws": workspace, "stores": ids},
    ).mappings()
    return [
        {"store_id": r["store_id"], "store_name": r["store_name"]}
        | _source(src, r[src], r["as_of"], MAX_AGE_HOURS)
        for r in rows
        for src in STORE_SOURCES
    ]


def quality(conn, workspace, stores: list[dict], currency: str, start: date, end: date) -> dict:
    """{"checks": [...], "sources": [...]}; amounts / shares as Decimal (formatted by the API)."""
    if not stores:
        return {"checks": [], "sources": []}
    ids = [s["id"] for s in stores]
    cells = report.build_book(conn, workspace, stores, start, end, currency).cells
    n = _counts(conn, workspace, ids, start, end)
    checks = []

    fx_days = {(c.store["id"], c.day) for c in cells if "FX_MISSING" in c.c.flags}
    if fx_days:
        checks.append(
            _check(
                "FX_MISSING",
                len(fx_days),
                f"{_plural(len(fx_days), 'store-day', 'store-days')} without a rate to {currency}",
            )
        )

    no_cogs = {
        c.variant
        for c in cells
        if c.variant and ("COGS_MISSING" in c.c.flags or (c.c.cogs is None and c.c.units))
    }
    if no_cogs:
        checks.append(
            _check(
                "COGS_MISSING",
                len(no_cogs),
                f"{_plural(len(no_cogs), 'product', 'products')} sold without a cost batch",
            )
        )

    # ponytail: FULFILMENT_ESTIMATE is per order cell, so an order with an actual courier
    # charge and a pick & pack estimate counts its shipping as estimated; split the flag per
    # component in report.add_fulfilment if that case shows up.
    shipped = [c for c in cells if c.c.shipping_costs is not None]
    estimated = [c for c in shipped if c.c.shipping_costs and "FULFILMENT_ESTIMATE" in c.c.flags]
    if estimated:
        part = _sum(estimated, "shipping_costs")
        checks.append(
            _check(
                "SHIPPING_ESTIMATED",
                len(estimated),
                f"{_plural(len(estimated), 'order', 'orders')} with shipping cost estimated"
                " from profiles",
                amount=-part,
                share=calcs.ratio(part, _sum(shipped, "shipping_costs")),
            )
        )

    fee_est = [c for c in cells if c.c.payment_fees and "PAYMENT_FEE_ESTIMATE" in c.c.flags]
    if fee_est:
        part = _sum(fee_est, "payment_fees")  # fees are signed negative
        checks.append(
            _check(
                "PAYMENT_FEE_ESTIMATED",
                len(fee_est),
                f"{_plural(len(fee_est), 'order', 'orders')} with payment fees estimated"
                " from gateway rules",
                amount=part,
                share=calcs.ratio(-part, -_sum(cells, "payment_fees")),
            )
        )

    if n["fees"]:
        fee_cells = [c for c in cells if c.c.unclassified_fees]
        checks.append(
            _check(
                "UNCLASSIFIED_FEE",
                n["fees"],
                f"{_plural(n['fees'], 'fee event', 'fee events')} without a P&L line"
                " (kept in totals)",
                amount=_sum(fee_cells, "unclassified_fees"),
            )
        )

    if n["courier"]:
        unmatched = [c for c in cells if "COURIER_UNMATCHED" in c.c.flags]
        checks.append(
            _check(
                "COURIER_UNMATCHED",
                n["courier"],
                f"{_plural(n['courier'], 'courier charge', 'courier charges')} not matched to an"
                " order (kept in shipping costs)",
                amount=-_sum(unmatched, "shipping_costs"),
            )
        )

    if n["locations"]:
        checks.append(
            _check(
                "UNMAPPED_LOCATION",
                n["locations"],
                f"{_plural(n['locations'], 'location', 'locations')} not mapped to a warehouse",
            )
        )

    if n["ad_days"]:
        checks.append(
            _check(
                "AD_SPEND_ESTIMATE",
                n["ad_days"],
                f"{_plural(n['ad_days'], 'account-day', 'account-days')} of ad spend from CSV"
                " estimates",
            )
        )

    found = sources(conn, workspace, ids)
    for s in found:
        if s["status"] == "STALE":
            checks.append(
                _check(
                    "SOURCE_STALE",
                    1,
                    f"stale {int(Decimal(s['age_hours']))} h",
                    source=f"{s['store_name']} · {SOURCE_LABEL[s['source']]}",
                )
            )

    if fx_days:  # converted money is unknown, never shown as a partial sum (CALC-026)
        for c in checks:
            c["amount"] = c["share"] = None
    checks.sort(key=lambda c: (SEVERITY[c["severity"]], -c["count"]))
    return {"checks": checks, "sources": found}
