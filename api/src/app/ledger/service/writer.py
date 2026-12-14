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
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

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


def _canonical(body: dict) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def append_raw(conn, store: StoreRef, kind: str, fact, source_ts: datetime | None) -> UUID | None:
    """Append the canonical body to ing.raw_payload; None when this exact content exists.

    ponytail: same key scheme as ingestion.service.shopify.record_page; merge the two when
    Shopify ingestion moves to the worker (M9).
    """
    body = to_body(fact)
    digest = hashlib.sha256(_canonical(body).encode()).hexdigest()
    ext = external_id(kind, fact)
    idem = hashlib.sha256(f"{store.connector_id}:{kind}:{ext}:{digest}".encode()).hexdigest()
    raw_id, now = uuid4(), datetime.now(UTC)
    claimed = conn.execute(
        text("""
        INSERT INTO ing.raw_receipt(workspace_id,connector_id,idempotency_key,raw_id,received_at)
        VALUES (:ws,:connector,:idem,:raw,:now) ON CONFLICT DO NOTHING RETURNING raw_id"""),
        {
            "ws": store.workspace_id,
            "connector": store.connector_id,
            "idem": idem,
            "raw": raw_id,
            "now": now,
        },
    ).scalar_one_or_none()
    if claimed is None:
        return None
    conn.execute(
        text("""
        INSERT INTO ing.raw_payload(id,workspace_id,connector_id,source_system,object_type,
          external_id,external_version,idempotency_key,received_at,source_ts,content_hash,body)
        VALUES (:raw,:ws,:connector,'synthetic',:kind,:ext,:version,:idem,:now,:ts,:hash,:body)
        """).bindparams(bindparam("body", type_=JSONB)),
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
    return conn.execute(text("SELECT nextval('ledger.revision_id_seq')")).scalar_one()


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
    conn.execute(
        text("""
        INSERT INTO ledger.revision(id,workspace_id,entity_type,entity_id,revision_no,cause,
          raw_payload_id,diff,supersedes_revision_id)
        VALUES (:id,:ws,:type,:entity,:no,:cause,:raw,:diff,:supersedes)
        """).bindparams(bindparam("diff", type_=JSONB)),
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
    rows = conn.execute(
        text("""
        SELECT channel_sku, variant_id FROM cost.sku_map
        WHERE workspace_id=:ws AND store_id=:store AND channel_sku = ANY(:skus)
          AND valid_from <= CAST(:day AS date)
          AND (valid_to IS NULL OR valid_to >= CAST(:day AS date))
        """),
        {"ws": store.workspace_id, "store": store.id, "skus": skus, "day": order.order_ts.date()},
    ).all()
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
        "sales_channel_detail": order.sales_channel_detail,
        "customer_id": order.customer_id,
        "ship_country": order.ship_country,
        "ship_region": order.ship_region,
        "tags": list(order.tags),
    }
    existing = conn.execute(
        text("""
        SELECT h.id, h.revision_id, r.revision_no FROM ledger.order_header h
        JOIN ledger.revision r ON r.id = h.revision_id
        WHERE h.workspace_id=:ws AND h.store_id=:store AND h.external_order_id=:ext"""),
        {"ws": store.workspace_id, "store": store.id, "ext": order.external_order_id},
    ).one_or_none()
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
        conn.execute(
            text("""
            INSERT INTO ledger.order_header(id,workspace_id,store_id,external_order_id,channel,
              legal_entity_id,sales_channel_detail,payment_method,fulfillment_channel,status,
              order_ts,currency,order_total,subtotal,tax_total,shipping_total,discount_total,
              customer_id,ship_country,ship_region,ship_region_source,raw_payload_id,revision_id,
              tags)
            VALUES (:id,:ws,:store,:ext,:channel,:entity,:sales_channel_detail,:payment_method,
              'SHOPIFY',:status,:order_ts,:currency,:order_total,:subtotal,:tax_total,
              :shipping_total,:discount_total,:customer_id,:ship_country,:ship_region,
              :region_source,:raw,:rev,:tags)"""),
            {**params, "id": order_id},
        )
    else:
        order_id, previous_rev, previous_no = existing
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
        conn.execute(
            text("""
            UPDATE ledger.order_header SET status=:status, order_ts=:order_ts, currency=:currency,
              order_total=:order_total, subtotal=:subtotal, tax_total=:tax_total,
              shipping_total=:shipping_total, discount_total=:discount_total,
              payment_method=:payment_method, sales_channel_detail=:sales_channel_detail,
              customer_id=:customer_id, ship_country=:ship_country, ship_region=:ship_region,
              ship_region_source=:region_source, raw_payload_id=:raw, revision_id=:rev,
              tags=:tags, updated_at=now()
            WHERE id=:id AND workspace_id=:ws"""),
            {**params, "id": order_id},
        )
    variants = _variant_ids(conn, store, order)
    for line in order.lines:
        variant = variants.get(line.channel_sku)
        if variant is None:
            result.unmapped_skus.add(line.channel_sku)  # SKU_UNMAPPED: never guessed (§4.2)
        conn.execute(
            text("""
            INSERT INTO ledger.order_line(workspace_id,order_id,external_line_id,channel_sku,
              variant_id,qty_ordered,qty_shipped,item_price,item_tax,promo_discount,shipping_price,
              shipping_tax,currency,revision_id)
            VALUES (:ws,:order,:ext,:sku,:variant,:qty,:qty,:price,:tax,:promo,:ship,:ship_tax,
              :currency,:rev)
            ON CONFLICT (order_id, external_line_id) DO UPDATE SET channel_sku=EXCLUDED.channel_sku,
              variant_id=EXCLUDED.variant_id, qty_ordered=EXCLUDED.qty_ordered,
              qty_shipped=EXCLUDED.qty_shipped, item_price=EXCLUDED.item_price,
              item_tax=EXCLUDED.item_tax, promo_discount=EXCLUDED.promo_discount,
              shipping_price=EXCLUDED.shipping_price, shipping_tax=EXCLUDED.shipping_tax,
              currency=EXCLUDED.currency, revision_id=EXCLUDED.revision_id"""),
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


def _order_refs(conn, store: StoreRef, external_order: str | None, external_line: str | None):
    if external_order is None:
        return None, None
    row = conn.execute(
        text("""
        SELECT h.id, l.id FROM ledger.order_header h
        LEFT JOIN ledger.order_line l ON l.order_id = h.id AND l.external_line_id = :line
        WHERE h.workspace_id=:ws AND h.store_id=:store AND h.external_order_id=:ext"""),
        {"ws": store.workspace_id, "store": store.id, "ext": external_order, "line": external_line},
    ).one_or_none()
    return (row[0], row[1]) if row else (None, None)


def write_refund(
    conn, store: StoreRef, refund: Refund, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    order_id, line_id = _order_refs(conn, store, refund.external_order_id, refund.external_line_id)
    rev_id = _revision_id(conn)
    refund_id = conn.execute(
        text("""
        INSERT INTO ledger.refund_event(workspace_id,store_id,order_id,order_line_id,
          external_refund_id,posted_ts,qty,refunded_amount,refunded_tax,refunded_shipping,currency,
          reason,return_condition,raw_payload_id,revision_id)
        VALUES (:ws,:store,:order,:line,:ext,:ts,:qty,:amount,:tax,:ship,:currency,:reason,
          :condition,:raw,:rev)
        ON CONFLICT DO NOTHING RETURNING id"""),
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
    ).scalar_one_or_none()
    if refund_id is None:
        result.duplicates += 1
        return
    _record_revision(conn, rev_id, store, "refund_event", refund_id, 1, cause, raw_id)


def taxonomy_id(conn, store: StoreRef, fee_code: str, result: WriteResult) -> UUID:
    """Registered taxonomy row for a fee code; unknown codes become 'unclassified' (GV-011)."""
    params = {"ws": store.workspace_id, "channel": store.channel, "code": fee_code}
    row = conn.execute(
        text("""
        SELECT id, pnl_line FROM ledger.fee_taxonomy
        WHERE workspace_id=:ws AND channel=:channel AND fee_code=:code"""),
        params,
    ).one_or_none()
    if row is None:
        conn.execute(
            text("""
            INSERT INTO ledger.fee_taxonomy(workspace_id,channel,fee_code,pnl_line)
            VALUES (:ws,:channel,:code,'unclassified') ON CONFLICT DO NOTHING"""),
            params,
        )
        row = conn.execute(
            text("""
            SELECT id, pnl_line FROM ledger.fee_taxonomy
            WHERE workspace_id=:ws AND channel=:channel AND fee_code=:code"""),
            params,
        ).one()
    if row[1] == "unclassified":
        result.unclassified_fee_codes.add(fee_code)  # UNKNOWN_FEE_CODE; still in totals
    return row[0]


def write_fee(
    conn, store: StoreRef, fee: Fee, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    order_id, _ = _order_refs(conn, store, fee.external_order_id, None)
    rev_id = _revision_id(conn)
    fee_id = conn.execute(
        text("""
        INSERT INTO ledger.fee_event(workspace_id,store_id,order_id,external_event_id,event_group,
          fee_code,taxonomy_id,posted_ts,amount,currency,tax_amount,raw_json,raw_payload_id,
          revision_id)
        VALUES (:ws,:store,:order,:ext,:group,:code,:taxonomy,:ts,:amount,:currency,:tax,:raw_json,
          :raw,:rev)
        ON CONFLICT DO NOTHING RETURNING id""").bindparams(bindparam("raw_json", type_=JSONB)),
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
    ).scalar_one_or_none()
    if fee_id is None:
        result.duplicates += 1
        return
    _record_revision(conn, rev_id, store, "fee_event", fee_id, 1, cause, raw_id)


def write_spend(
    conn, store: StoreRef, spend: SpendDay, raw_id: UUID, cause: str, result: WriteResult
) -> None:
    account = conn.execute(
        text("""
        SELECT id FROM ads.ad_account WHERE workspace_id=:ws AND platform=:platform
          AND external_account_id=:ext"""),
        {"ws": store.workspace_id, "platform": spend.platform, "ext": spend.external_account_id},
    ).scalar_one_or_none()
    if account is None:
        raise ValueError("ad account is not registered for this workspace")
    rev_id = _revision_id(conn)
    # API spend supersedes CSV spend for the same account x day, never the reverse (rule 15).
    written = conn.execute(
        text("""
        INSERT INTO ads.ad_spend_day(workspace_id,store_id,day,ad_account_id,platform,level,spend,
          currency,source,built_from_revision_id)
        VALUES (:ws,:store,:day,:account,:platform,'account',:spend,:currency,:source,:rev)
        ON CONFLICT (store_id, day, ad_account_id, level, ad_entity_id, product_master_id)
        DO UPDATE SET spend=EXCLUDED.spend, currency=EXCLUDED.currency, source=EXCLUDED.source,
          restated_at=now(), built_from_revision_id=EXCLUDED.built_from_revision_id, built_at=now()
        WHERE ads.ad_spend_day.source = 'csv_upload' OR EXCLUDED.source = 'api'
        RETURNING 1"""),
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
    ).scalar_one_or_none()
    if written is None:
        result.duplicates += 1
        return
    entity = uuid5(SPEND_NS, f"{store.id}:{account}:{spend.day.isoformat()}")
    count = conn.execute(
        text("""
        SELECT count(*) FROM ledger.revision WHERE entity_type='ad_spend_day' AND entity_id=:id"""),
        {"id": entity},
    ).scalar_one()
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
    conn, store: StoreRef, facts, cause: str = "ingest", result: WriteResult | None = None
) -> WriteResult:
    """Raw-first write of each fact; identical content is skipped (ingest idempotent)."""
    result = result or WriteResult()
    for fact in facts:
        kind, writer = WRITERS[type(fact)]
        source_ts = getattr(fact, "order_ts", None) or getattr(fact, "posted_ts", None)
        raw_id = append_raw(conn, store, kind, fact, source_ts)
        if raw_id is None:
            result.duplicates += 1
            continue
        result.raw_written += 1
        writer(conn, store, fact, raw_id, cause, result)
    return result
