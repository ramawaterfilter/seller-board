# ruff: noqa: E501
"""Shopify raw -> ledger normalisation (WP-12 / WP-35; spec §4.1-§4.2). Sync functions over a
SQLAlchemy session (run_sync). Reads only the latest raw version of each object (raw stays
append-only), so running it again is a no-op and a rebuild replays from raw. Writes through the
ledger writer (revisions, idempotent lines and refunds), the costing catalogue (product,
variant, SKU map by Shopify variant id) and inventory snapshots through the location map
(CALC-092: each mapped location counts once in its warehouse pool)."""

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from app.costing.service import products as catalogue_rows
from app.errors import AppError
from app.ingestion.domain.shopify_map import map_order
from app.ingestion.repo import normalize as repo
from app.inventory.service import stock_feeds as stock_sources
from app.ledger.domain.facts import Fee
from app.ledger.service.writer import (
    StoreRef,
    WriteResult,
    register_fee_code,
    write_fee,
    write_order,
    write_refund,
)


def store_for(conn, workspace, connector_id) -> tuple[dict, StoreRef]:
    row = repo.connector_store(conn, workspace, connector_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Connection was not found.")
    if row["store_id"] is None:
        raise AppError(409, "CONNECTOR_NOT_LINKED", "Link this connection to a store first.")
    if row["legal_entity_id"] is None:
        raise AppError(
            409, "STORE_ENTITY_MISSING", "Give the store a legal entity in Account settings first."
        )
    if row["channel"] != "shopify":
        raise AppError(
            409, "STORE_CHANNEL_MISMATCH", "A Shopify connection must feed a Shopify store."
        )
    return dict(row), StoreRef(
        row["store_id"], workspace, "shopify", row["legal_entity_id"], connector_id
    )


def catalogue(conn, workspace, connector_id, store: StoreRef) -> dict:
    """Products and variants -> cost catalogue; SKU map keyed by SKU (variant id when the SKU is
    blank) and carrying the Shopify variant id. An existing internal SKU is reused, never copied."""
    titles = {
        r["external_id"]: r["body"].get("title") or ""
        for r in repo.latest(conn, workspace, connector_id, "product")
    }
    mapped = created = 0
    for r in repo.latest(conn, workspace, connector_id, "variant"):
        body = r["body"]
        key = (body.get("sku") or r["external_id"])[:120]
        title = titles.get((body.get("product") or {}).get("id"), "") or key
        if body.get("title") and body["title"] != "Default Title":
            title = f"{title} · {body['title']}"
        variant = repo.variant_by_sku(conn, workspace, key)
        if variant is None:
            product = catalogue_rows.upsert_product(conn, workspace, key, title[:300])
            variant = catalogue_rows.upsert_variant(conn, workspace, product, key)
            created += 1
        done = catalogue_rows.add_sku_map(
            conn,
            {
                "ws": workspace,
                "s": store.id,
                "v": variant,
                "k": key,
                "gid": r["external_id"],
                "by": "sku" if body.get("sku") else "shopify_variant_id",
            },
        )
        mapped += done is not None
        catalogue_rows.fill_barcodes(conn, store.id, key, body.get("barcode"))
    return {"variants_created": created, "sku_maps_added": mapped}


def inventory(conn, workspace, connector_id, store: StoreRef, day) -> dict:
    """Latest inventory levels -> one snapshot per warehouse and variant for the store's day.
    Owner decision 2026-12-19: several Shopify listings can share a SKU (copies, drafts, archived
    sale listings, tests), each with its own stock count; only ACTIVE listings count, summed per
    SKU. A listing is matched by its Shopify variant id, else by its SKU."""
    status = {
        r["external_id"]: r["body"].get("status")
        for r in repo.latest(conn, workspace, connector_id, "product")
    }
    item_of = {}  # inventory item -> (variant gid, SKU key, product status)
    for r in repo.latest(conn, workspace, connector_id, "variant"):
        body = r["body"]
        item = (body.get("inventoryItem") or {}).get("id")
        if item:
            key = (body.get("sku") or r["external_id"])[:120]
            item_of[item] = (
                r["external_id"],
                key,
                status.get((body.get("product") or {}).get("id")),
            )
    by_gid = repo.variants_by_shopify_gid(conn, workspace, store.id)
    by_sku = repo.variants_by_channel_sku(conn, workspace, store.id)
    locations = repo.shopify_locations(conn, workspace)  # name -> warehouse | None (not stock)
    feed_counts = stock_sources.feed_owned(conn, workspace)  # these count from a stock feed
    totals: dict = defaultdict(lambda: [0, 0])
    unmapped_locations, unmapped_items, inactive = set(), 0, 0
    for r in repo.latest(conn, workspace, connector_id, "inventory_level"):
        body = r["body"]
        if body["location"]["name"] not in locations:
            unmapped_locations.add(body["location"]["name"])
            continue
        warehouse = locations[body["location"]["name"]]
        if warehouse is None or warehouse in feed_counts:
            continue  # "not stock", or the warehouse counts from a feed (never both)
        gid, key, product_status = item_of.get(body.get("parent_id"), (None, None, None))
        if product_status != "ACTIVE":
            inactive += 1  # draft / unlisted / archived listing: its count is not stock
            continue
        variant = by_gid.get(gid) or by_sku.get(key)
        if variant is None:
            unmapped_items += 1
            continue
        q = {x["name"]: int(x["quantity"] or 0) for x in body.get("quantities") or []}
        totals[(warehouse, variant)][0] += max(0, q.get("available", 0))
        totals[(warehouse, variant)][1] += max(0, q.get("committed", 0))
    stale = stock_sources.shopify_snapshot_keys(conn, workspace, day) - set(totals)
    for warehouse, variant in stale:  # no active listing any more: zero, not yesterday's pick
        if warehouse not in feed_counts:
            totals[(warehouse, variant)] = [0, 0]
    for (warehouse, variant), (available, reserved) in totals.items():
        stock_sources.upsert_shopify_snapshot(
            conn,
            {
                "ws": workspace,
                "w": warehouse,
                "v": variant,
                "d": day,
                "a": available,
                "r": reserved,
            },
        )
    return {
        "snapshots": len(totals),
        "unmapped_locations": sorted(unmapped_locations),
        "unmapped_items": unmapped_items,
        "inactive_listings": inactive,
    }


def orders(conn, workspace, connector_id, store: StoreRef, tax_inclusive: bool) -> dict:
    lines_by_order: dict = defaultdict(list)
    for r in repo.latest(conn, workspace, connector_id, "order_line"):
        lines_by_order[r["body"].get("parent_id")].append(r["body"])
    done = repo.written_orders(conn, workspace, store.id)
    rekey = repo.orders_keyed_by_line_id(conn, workspace, store.id)
    result, flags = WriteResult(), defaultdict(int)
    written = skipped = refunds = invalid = 0
    for r in repo.latest(conn, workspace, connector_id, "order"):
        named = r["external_id"] in rekey and any(
            ln.get("customName") for ln in lines_by_order.get(r["external_id"], [])
        )
        if done.get(r["external_id"]) == r["id"] and not named:
            skipped += 1
            continue
        try:
            order, refund_facts, order_flags = map_order(
                r["body"], lines_by_order.get(r["external_id"], []), tax_inclusive
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            invalid += 1  # an order without lines or with malformed money stays in raw, reported
            continue
        for f in order_flags:
            flags[f] += 1
        write_order(conn, store, order, r["id"], "ingest", result)
        for refund in refund_facts:
            write_refund(conn, store, refund, r["id"], "ingest", result)
            refunds += 1
        written += 1
    return {
        "orders_written": written,
        # REQ-174: orders of a closed month whose difference posted to the first open month
        "orders_restated_as_delta": len(result.restated_as_delta),
        "orders_unchanged": skipped,
        "orders_invalid": invalid,
        "refund_rows": refunds,
        "unmapped_skus": sorted(result.unmapped_skus),
        "flags": dict(flags),
    }


# Shopify Payments fees on order transactions (OrderTransaction.fees, read_orders; verified
# 2026-12-18): the processing fee is the order's payment fee (CALC-022); any other fee type keeps
# its own code and stays in totals as Unclassified until mapped (GV-011).
PAYMENT_FEE_CODE = "SHOPIFY_PAYMENTS_FEE"


def payment_fees(conn, workspace, connector_id, store: StoreRef) -> dict:
    """Fees of successful order transactions -> ledger.fee_event (cost negative), linked to the
    order. Idempotent per fee id. An order with an actual fee drops its rule estimate
    (has_actual_payment_fee). PayPal and other gateways carry no fees here (CON-07)."""
    result, written, registered, known = WriteResult(), 0, False, 0
    in_ledger = repo.written_orders(conn, workspace, store.id)
    seen = repo.payment_fee_ids(conn, workspace, store.id)  # one read, not 4 queries per fee
    for r in repo.latest(conn, workspace, connector_id, "order"):
        if r["external_id"] not in in_ledger:
            continue  # order not written yet (invalid or lines missing): its fees wait for it
        for t in r["body"].get("transactions") or []:
            if t.get("status") != "SUCCESS":
                continue
            for f in t.get("fees") or []:
                fee = Decimal(f["amount"]["shopMoney"]["amount"])
                if fee == 0:
                    continue
                if f["id"] in seen:  # stored already, or on another transaction of the order
                    known += 1
                    continue
                seen.add(f["id"])
                if not registered:
                    register_fee_code(conn, store, PAYMENT_FEE_CODE, "payment_fee")
                    registered = True
                kind = (f.get("type") or "unknown").upper()
                tax = f.get("taxAmount")
                before = result.duplicates
                write_fee(
                    conn,
                    store,
                    Fee(
                        external_event_id=f["id"],
                        external_order_id=r["external_id"],
                        event_group="ShopifyPayments",
                        fee_code=PAYMENT_FEE_CODE
                        if kind == "PROCESSING_FEE"
                        else f"SHOPIFY_PAYMENTS_{kind}",
                        posted_ts=datetime.fromisoformat(
                            (t.get("processedAt") or r["body"]["createdAt"]).replace("Z", "+00:00")
                        ),
                        amount=-fee,
                        currency=f["amount"]["shopMoney"]["currencyCode"],
                        tax_amount=-Decimal(tax["shopMoney"]["amount"]) if tax else None,
                    ),
                    r["id"],
                    "ingest",
                    result,
                )
                written += result.duplicates == before
    return {
        "fees_written": written,
        "fees_unchanged": known + result.duplicates,
        "unclassified_fee_codes": sorted(result.unclassified_fee_codes),
    }


def rematch(conn, workspace, store_id, skus: set[str]) -> int:
    """After a manual SKU map: re-write the orders that still have an unmatched line for these
    SKUs, from the raw version they were last written from (ledger revision 'replay'; a closed
    month's order posts its difference to the first open month, REQ-174). An order whose newer
    raw version is not normalized yet is left to normalize, which also writes its refunds and
    applies the map. Non-Shopify stores: 0 (their future lines match through the map)."""
    connector_id = repo.shopify_connector_of(conn, workspace, store_id)
    if connector_id is None:
        return 0
    targets = repo.orders_with_unmapped(conn, workspace, store_id, sorted(skus))
    if not targets:
        return 0
    row, store = store_for(conn, workspace, connector_id)
    written = repo.written_orders(conn, workspace, store_id)
    lines_by_order: dict = defaultdict(list)
    for r in repo.latest(conn, workspace, connector_id, "order_line"):
        if r["body"].get("parent_id") in targets:
            lines_by_order[r["body"]["parent_id"]].append(r["body"])
    result, rewritten = WriteResult(), 0
    for r in repo.latest(conn, workspace, connector_id, "order"):
        if r["external_id"] not in targets or written.get(r["external_id"]) != r["id"]:
            continue
        try:
            order, _, _ = map_order(
                r["body"], lines_by_order.get(r["external_id"], []), row["tax_basis"] != "exclusive"
            )
        except (ValueError, KeyError, TypeError):
            continue  # malformed orders stay in raw, as in normalize
        write_order(conn, store, order, r["id"], "replay", result)
        rewritten += 1
    return rewritten


def normalize(conn, workspace, connector_id: UUID, today=None) -> dict:
    """Catalogue first (so lines map to variants), then inventory, then orders and refunds."""
    repo.set_workspace(conn, workspace)
    row, store = store_for(conn, workspace, connector_id)
    day = today or datetime.now(UTC).astimezone(ZoneInfo(row["timezone"])).date()
    summary = {
        "catalogue": catalogue(conn, workspace, connector_id, store),
        "inventory": inventory(conn, workspace, connector_id, store, day),
        "orders": orders(conn, workspace, connector_id, store, row["tax_basis"] != "exclusive"),
        "payment_fees": payment_fees(conn, workspace, connector_id, store),
        "day": day.isoformat(),
    }
    repo.save_summary(conn, workspace, connector_id, summary)
    return summary


def reconciliation(conn, workspace, connector_id) -> list[dict]:
    """Parallel-run check (WP-34): per store-local day, orders and totals in raw (latest
    versions) against the ledger. A difference means raw not yet normalised or rejected."""
    row, store = store_for(conn, workspace, connector_id)
    return repo.reconciliation(conn, workspace, connector_id, store.id, row["timezone"])
