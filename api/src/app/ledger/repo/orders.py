"""ledger.order_header / ledger.order_line writes, ledger.fulfilment_tracking AWB links and
the cost.sku_map lookup they use (SKU_UNMAPPED is never guessed, spec §4.2)."""

from sqlalchemy import text


def variant_ids(conn, params: dict) -> list:
    return conn.execute(
        text("""
        SELECT channel_sku, variant_id FROM cost.sku_map
        WHERE workspace_id=:ws AND store_id=:store AND channel_sku = ANY(:skus)
          AND valid_from <= CAST(:day AS date)
          AND (valid_to IS NULL OR valid_to >= CAST(:day AS date))
        """),
        params,
    ).all()


def find_header(conn, params: dict):
    return conn.execute(
        text("""
        SELECT h.id, h.revision_id, r.revision_no FROM ledger.order_header h
        JOIN ledger.revision r ON r.id = h.revision_id
        WHERE h.workspace_id=:ws AND h.store_id=:store AND h.external_order_id=:ext"""),
        params,
    ).one_or_none()


def in_closed_period(conn, params: dict) -> bool:
    """REQ-174: the existing order posts in a closed month (by its stored date, or by the restated
    date :ts) - a restatement would change that month (ws.posted_day, migration 0029)."""
    month = (
        "to_char(ws.posted_day(h.workspace_id, ({ts} AT TIME ZONE s.timezone)::date,"
        " h.created_at), 'YYYY-MM')"
    )
    closed = "ws.closed_before(h.workspace_id, {m}, 'infinity')"
    return conn.execute(
        text(f"""
        SELECT {closed.format(m=month.format(ts="h.order_ts"))}
            OR {closed.format(m=month.format(ts="CAST(:ts AS timestamptz)"))}
        FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
        WHERE h.id = :id AND h.workspace_id = :ws"""),
        params,
    ).scalar_one()


def insert_header(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ledger.order_header(id,workspace_id,store_id,external_order_id,channel,
              legal_entity_id,sales_channel_detail,order_name,payment_method,fulfillment_channel,
              status,
              order_ts,currency,order_total,subtotal,tax_total,shipping_total,discount_total,
              customer_id,ship_country,ship_region,ship_region_source,raw_payload_id,revision_id,
              tags)
            VALUES (:id,:ws,:store,:ext,:channel,:entity,:sales_channel_detail,:order_name,
              :payment_method,
              'SHOPIFY',:status,:order_ts,:currency,:order_total,:subtotal,:tax_total,
              :shipping_total,:discount_total,:customer_id,:ship_country,:ship_region,
              :region_source,:raw,:rev,:tags)"""),
        params,
    )


def update_header(conn, params: dict) -> None:
    conn.execute(
        text("""
            UPDATE ledger.order_header SET status=:status, order_ts=:order_ts, currency=:currency,
              order_total=:order_total, subtotal=:subtotal, tax_total=:tax_total,
              shipping_total=:shipping_total, discount_total=:discount_total,
              payment_method=:payment_method, sales_channel_detail=:sales_channel_detail,
              order_name=:order_name,
              customer_id=:customer_id, ship_country=:ship_country, ship_region=:ship_region,
              ship_region_source=:region_source, raw_payload_id=:raw, revision_id=:rev,
              tags=:tags, updated_at=now()
            WHERE id=:id AND workspace_id=:ws"""),
        params,
    )


def upsert_line(conn, params: dict) -> None:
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
        params,
    )


def order_refs(conn, params: dict):
    return conn.execute(
        text("""
        SELECT h.id, l.id FROM ledger.order_header h
        LEFT JOIN ledger.order_line l ON l.order_id = h.id AND l.external_line_id = :line
        WHERE h.workspace_id=:ws AND h.store_id=:store AND h.external_order_id=:ext"""),
        params,
    ).one_or_none()


async def remember_awb(session, workspace, store_id, order_id, awb, provider) -> None:
    """ledger.fulfilment_tracking link learnt from a courier file (called by ingestion)."""
    await session.execute(
        text("""
            INSERT INTO ledger.fulfilment_tracking (workspace_id, store_id, order_id, awb,
              provider_code, source)
            VALUES (:ws, :store, :order, :awb, :provider, 'courier_file')
            ON CONFLICT (store_id, awb, order_id) DO NOTHING"""),
        {
            "ws": workspace,
            "store": store_id,
            "order": order_id,
            "awb": awb,
            "provider": provider,
        },
    )
