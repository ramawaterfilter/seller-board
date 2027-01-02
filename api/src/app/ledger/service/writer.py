"""Raw-first, idempotent ledger writer (spec §4.1-§4.2, §5.2). WP-06.

Every fact is appended to ing.raw_payload first (content-hash idempotency through
ing.raw_receipt), then written to the ledger with a ledger.revision row. Functions take a
synchronous SQLAlchemy Connection/Session so scripts and tests call them directly and the
async API/worker can use AsyncSession.run_sync. Callers set app.workspace_id; every query
also filters workspace_id explicitly.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from app.ledger.domain.facts import Fee, Order, Refund, SpendDay, external_id, to_body
from app.ledger.repo import events, orders, raw, revisions

SPEND_NS = UUID("5b2f9c1e-0d7a-4c8e-9f1a-2c3d4e5f6a7b")


@dataclass
class StoreRef:
    """The ws.store values copied onto every fact row (§3.1 channel and entity on facts)."""

    id: UUID
    workspace_id: UUID
    channel: str
    legal_entity_id: UUID
    connector_id: UUID


@dataclass
class WriteResult:
    raw_written: int = 0
    duplicates: int = 0
    unclassified_fee_codes: set[str] = field(default_factory=set)
    unmapped_skus: set[str] = field(default_factory=set)
    # REQ-174: orders of a closed month restated as posted differences (their lines stay frozen)
    restated_as_delta: set[str] = field(default_factory=set)


def _canonical(body: dict) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def append_raw(
    conn, store: StoreRef, kind: str, fact, source_ts: datetime | None, nonce: str = ""
) -> UUID | None:
    """Append the canonical body to ing.raw_payload; None when this exact content exists.
    `nonce` makes a deliberate re-entry of earlier content a new receipt (manual ad spend
    A -> B -> A); callers that pass one skip unchanged facts themselves.

    ponytail: same key scheme as ingestion.service.shopify.record_page; merge the two when
    Shopify ingestion moves to the worker (M9).
    """
    body = to_body(fact)
    digest = hashlib.sha256(_canonical(body).encode()).hexdigest()
    ext = external_id(kind, fact)
    key = f"{store.connector_id}:{kind}:{ext}:{digest}" + (f":{nonce}" if nonce else "")
    idem = hashlib.sha256(key.encode()).hexdigest()
    raw_id, now = uuid4(), datetime.now(UTC)
    claimed = raw.claim_receipt(
        conn,
        {
            "ws": store.workspace_id,
            "connector": store.connector_id,
            "idem": idem,
            "raw": raw_id,
            "now": now,
        },
    )
    if claimed is None:
        return None
    raw.insert_payload(
        conn,
        {
            "raw": raw_id,
            "ws": store.workspace_id,
            "connector": store.connector_id,
            "kind": f"synthetic_{kind}",
            "ext": ext,
            "version": digest[:16],
            "idem": idem,
            "now": now,
            "ts": source_ts,
            "hash": digest,
            "body": body,
        },
    )
    return raw_id


def _revision_id(conn) -> int:
    return revisions.next_id(conn)


def _record_revision(
    conn,
    rev_id: int,
    store: StoreRef,
    entity_type: str,
    entity_id: UUID,
    revision_no: int,
    cause: str,
    raw_id: UUID,
    diff: dict | None = None,
    supersedes: int | None = None,
) -> None:
    revisions.insert(
        conn,
        {
            "id": rev_id,
            "ws": store.workspace_id,
            "type": entity_type,
            "entity": entity_id,
            "no": revision_no,
            "cause": cause,
            "raw": raw_id,
            "diff": diff,
            "supersedes": supersedes,
        },
    )


def _variant_ids(conn, store: StoreRef, order: Order) -> dict[str, UUID]:
    skus = sorted({line.channel_sku for line in order.lines})
    rows = orders.variant_ids(
        conn,
        {"ws": store.workspace_id, "store": store.id, "skus": skus, "day": order.order_ts.date()},
    )
    return {sku: variant for sku, variant in rows}


def write_order(
    conn, store: StoreRef, order: Order, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    header = {
        "status": order.status,
        "order_ts": order.order_ts,
        "currency": order.currency,
        "order_total": order.order_total,
        "subtotal": order.subtotal,
        "tax_total": order.tax_total,
        "shipping_total": order.shipping_total,
        "discount_total": order.discount_total,
        "payment_method": order.payment_method,
        "payment_gateway": order.payment_gateway,
        "sales_channel_detail": order.sales_channel_detail,
        "order_name": order.order_name,
        "customer_id": order.customer_id,
        "ship_country": order.ship_country,
        "ship_region": order.ship_region,
        "tags": list(order.tags),
    }
    existing = orders.find_header(
        conn, {"ws": store.workspace_id, "store": store.id, "ext": order.external_order_id}
    )
    rev_id = _revision_id(conn)
    params = {
        **header,
        "ws": store.workspace_id,
        "store": store.id,
        "ext": order.external_order_id,
        "channel": store.channel,
        "entity": store.legal_entity_id,
        "raw": raw_id,
        "rev": rev_id,
        "region_source": "shopify_address" if order.ship_region else "unknown",
    }
    if existing is None:
        order_id = uuid4()
        _record_revision(conn, rev_id, store, "order_header", order_id, 1, cause, raw_id)
        orders.insert_header(
            conn,
            {**params, "id": order_id},
        )
    else:
        order_id, previous_rev, previous_no = existing
        if orders.posts_as_delta(
            conn, {"ws": store.workspace_id, "id": order_id, "ts": order.order_ts}
        ):
            _post_delta(conn, store, order, order_id, raw_id, rev_id, result)
            # The header still records which raw it was read from (its own revision; the
            # restatement, if any, used rev_id): otherwise normalise re-reads and re-posts the
            # order on every run and its order-level refund rows come back as duplicates.
            hdr_rev = _revision_id(conn)
            _record_revision(
                conn,
                hdr_rev,
                store,
                "order_header",
                order_id,
                previous_no + 1,
                cause,
                raw_id,
                {"restated": [], "lines_frozen": True},
                supersedes=previous_rev,
            )
            orders.mark_header_raw(
                conn, {"ws": store.workspace_id, "id": order_id, "raw": raw_id, "rev": hdr_rev}
            )
            return
        # ponytail: diff records which values were re-stated, not a full JSON Patch.
        _record_revision(
            conn,
            rev_id,
            store,
            "order_header",
            order_id,
            previous_no + 1,
            cause,
            raw_id,
            {"restated": sorted(header)},
            supersedes=previous_rev,
        )
        orders.update_header(
            conn,
            {**params, "id": order_id},
        )
    variants = _variant_ids(conn, store, order)
    for line in order.lines:
        variant = variants.get(line.channel_sku)
        if variant is None:
            result.unmapped_skus.add(line.channel_sku)  # SKU_UNMAPPED: never guessed (§4.2)
        orders.upsert_line(
            conn,
            {
                "ws": store.workspace_id,
                "order": order_id,
                "ext": line.external_line_id,
                "sku": line.channel_sku,
                "variant": variant,
                "qty": line.qty,
                "price": line.item_price,
                "tax": line.item_tax,
                "promo": line.promo_discount,
                "ship": line.shipping_price,
                "ship_tax": line.shipping_tax,
                "currency": order.currency,
                "rev": rev_id,
            },
        )


DELTA = ("qty", "item_price", "item_tax", "promo_discount", "shipping_price", "shipping_tax")


def restatement_delta(counted: list[dict], new: list[dict]) -> list[dict]:
    """REQ-174: signed rows (new minus counted) per (line, sku, variant, currency); a line whose
    variant or currency changed is reversed under the old key and booked under the new one."""

    def keyed(rows):
        out: dict[tuple, dict] = {}
        for r in rows:
            key = (r["external_line_id"], r["channel_sku"], r["variant_id"], r["currency"])
            acc = out.setdefault(key, dict.fromkeys(DELTA, 0))
            for c in DELTA:
                acc[c] += r[c]
        return out

    old, fresh = keyed(counted), keyed(new)
    rows = []
    for key in sorted(old.keys() | fresh.keys(), key=str):
        diff = {c: fresh.get(key, {}).get(c, 0) - old.get(key, {}).get(c, 0) for c in DELTA}
        if any(diff.values()):
            ext, sku, variant, currency = key
            rows.append({"ext": ext, "sku": sku, "variant": variant, "currency": currency, **diff})
    return rows


def _post_delta(conn, store: StoreRef, order: Order, order_id, raw_id, rev_id, result) -> None:
    """A closed month keeps its figures (REQ-174, owner decision 2026-12-17): the order's lines
    stay as closed and the difference is appended to ledger.order_restatement, which the book
    posts in the store's first open month with ORIGINAL:<month> lineage. Header-only changes
    (status, tags, destination) are not posted while the lines are frozen.
    Re-running a normalisation finds no difference and writes nothing (idempotent)."""
    params = {"ws": store.workspace_id, "id": order_id}
    variants = _variant_ids(conn, store, order)
    new = [
        {
            "external_line_id": ln.external_line_id,
            "channel_sku": ln.channel_sku,
            "variant_id": variants.get(ln.channel_sku),
            "currency": order.currency,
            "qty": ln.qty,
            "item_price": ln.item_price,
            "item_tax": ln.item_tax,
            "promo_discount": ln.promo_discount,
            "shipping_price": ln.shipping_price,
            "shipping_tax": ln.shipping_tax,
        }
        for ln in order.lines
    ]
    rows = restatement_delta(orders.counted_lines(conn, params), new)
    if not rows:
        return
    no = revisions.count_for(conn, "order_restatement", order_id) + 1
    _record_revision(
        conn,
        rev_id,
        store,
        "order_restatement",
        order_id,
        no,
        "restatement",
        raw_id,
        {"posted_as_delta": sorted({r["ext"] for r in rows})},
    )
    for r in rows:
        orders.insert_restatement(
            conn,
            {
                **{c: r[c] for c in DELTA},
                "ws": store.workspace_id,
                "store": store.id,
                "order": order_id,
                "ext": r["ext"],
                "sku": r["sku"],
                "variant": r["variant"],
                "currency": r["currency"],
                "raw": raw_id,
                "rev": rev_id,
            },
        )
    result.restated_as_delta.add(order.external_order_id)


def _order_refs(conn, store: StoreRef, external_order: str | None, external_line: str | None):
    if external_order is None:
        return None, None
    row = orders.order_refs(
        conn,
        {"ws": store.workspace_id, "store": store.id, "ext": external_order, "line": external_line},
    )
    return (row[0], row[1]) if row else (None, None)


def write_refund(
    conn, store: StoreRef, refund: Refund, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    order_id, line_id = _order_refs(conn, store, refund.external_order_id, refund.external_line_id)
    rev_id = _revision_id(conn)
    refund_id = events.insert_refund(
        conn,
        {
            "ws": store.workspace_id,
            "store": store.id,
            "order": order_id,
            "line": line_id,
            "ext": refund.external_refund_id,
            "ts": refund.posted_ts,
            "qty": refund.qty,
            "amount": refund.refunded_amount,
            "tax": refund.refunded_tax,
            "ship": refund.refunded_shipping,
            "currency": refund.currency,
            "reason": refund.reason,
            "condition": refund.return_condition,
            "raw": raw_id,
            "rev": rev_id,
        },
    )
    if refund_id is None:
        result.duplicates += 1
        return
    _record_revision(conn, rev_id, store, "refund_event", refund_id, 1, cause, raw_id)


def taxonomy_id(conn, store: StoreRef, fee_code: str, result: WriteResult) -> UUID:
    """Registered taxonomy row for a fee code; unknown codes become 'unclassified' (GV-011)."""
    params = {"ws": store.workspace_id, "channel": store.channel, "code": fee_code}
    row = events.find_taxonomy(conn, params)
    if row is None:
        events.insert_unclassified(conn, params)
        row = events.get_taxonomy(conn, params)
    if row[1] == "unclassified":
        result.unclassified_fee_codes.add(fee_code)  # UNKNOWN_FEE_CODE; still in totals
    return row[0]


def register_fee_code(conn, store: StoreRef, fee_code: str, pnl_line: str) -> None:
    """Seed a provider-documented fee code (e.g. the Shopify Payments processing fee) on its P&L
    line before its events arrive; unknown codes still default to Unclassified (GV-011)."""
    events.insert_known(
        conn,
        {"ws": store.workspace_id, "channel": store.channel, "code": fee_code, "line": pnl_line},
    )


def write_fee(
    conn, store: StoreRef, fee: Fee, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    order_id, _ = _order_refs(conn, store, fee.external_order_id, None)
    rev_id = _revision_id(conn)
    fee_id = events.insert_fee(
        conn,
        {
            "ws": store.workspace_id,
            "store": store.id,
            "order": order_id,
            "ext": fee.external_event_id,
            "group": fee.event_group,
            "code": fee.fee_code,
            "taxonomy": taxonomy_id(conn, store, fee.fee_code, result),
            "ts": fee.posted_ts,
            "amount": fee.amount,
            "currency": fee.currency,
            "tax": fee.tax_amount,
            "raw_json": to_body(fee),
            "raw": raw_id,
            "rev": rev_id,
        },
    )
    if fee_id is None:
        result.duplicates += 1
        return
    _record_revision(conn, rev_id, store, "fee_event", fee_id, 1, cause, raw_id)


def write_spend(
    conn, store: StoreRef, spend: SpendDay, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    account = events.ad_account(
        conn,
        {"ws": store.workspace_id, "platform": spend.platform, "ext": spend.external_account_id},
    )
    if account is None:
        raise ValueError("ad account is not registered for this workspace")
    rev_id = _revision_id(conn)
    # API spend supersedes CSV spend for the same account x day, never the reverse (rule 15).
    written = events.upsert_spend(
        conn,
        {
            "ws": store.workspace_id,
            "store": store.id,
            "day": spend.day,
            "account": account,
            "platform": spend.platform,
            "spend": spend.spend,
            "currency": spend.currency,
            "source": spend.source,
            "rev": rev_id,
        },
    )
    if written is None:
        result.duplicates += 1
        return
    entity = uuid5(SPEND_NS, f"{store.id}:{account}:{spend.day.isoformat()}")
    count = revisions.count_for_spend_day(conn, entity)
    _record_revision(
        conn,
        rev_id,
        store,
        "ad_spend_day",
        entity,
        count + 1,
        cause if count == 0 else "restatement",
        raw_id,
    )


WRITERS = {
    Order: ("order", write_order),
    Refund: ("refund", write_refund),
    Fee: ("fee", write_fee),
    SpendDay: ("spend_day", write_spend),
}


def ingest(
    conn,
    store: StoreRef,
    facts,
    cause: str = "ingest",
    result: WriteResult | None = None,
    nonce: str = "",
) -> WriteResult:
    """Raw-first write of each fact; identical content is skipped (ingest idempotent)."""
    result = result or WriteResult()
    for fact in facts:
        kind, writer = WRITERS[type(fact)]
        source_ts = getattr(fact, "order_ts", None) or getattr(fact, "posted_ts", None)
        raw_id = append_raw(conn, store, kind, fact, source_ts, nonce)
        if raw_id is None:
            result.duplicates += 1
            continue
        result.raw_written += 1
        writer(conn, store, fact, raw_id, cause, result)
    return result
