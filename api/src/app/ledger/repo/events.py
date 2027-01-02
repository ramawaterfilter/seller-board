"""ledger.refund_event, ledger.fee_event (+ ledger.fee_taxonomy) and ads.ad_spend_day writes.
Inserts are ON CONFLICT DO NOTHING so a replayed fact counts as a duplicate."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


def insert_refund(conn, params: dict):
    """The UNIQUE (store, external_refund_id, order_line_id) key treats NULL line ids as distinct,
    so an order-level (shipping) refund row would insert again on every re-write: the NOT EXISTS
    with IS NOT DISTINCT FROM is the real duplicate check (CALC-004).
    # ponytail: normalise runs one connector at a time; no lock needed for the race."""
    return conn.execute(
        text("""
        INSERT INTO ledger.refund_event(workspace_id,store_id,order_id,order_line_id,
          external_refund_id,posted_ts,qty,refunded_amount,refunded_tax,refunded_shipping,currency,
          reason,return_condition,raw_payload_id,revision_id)
        SELECT :ws,:store,:order,:line,:ext,:ts,:qty,:amount,:tax,:ship,:currency,:reason,
          :condition,:raw,:rev
        WHERE NOT EXISTS (SELECT 1 FROM ledger.refund_event e WHERE e.store_id = :store
          AND e.external_refund_id = :ext AND e.order_line_id IS NOT DISTINCT FROM :line)
        ON CONFLICT DO NOTHING RETURNING id"""),
        params,
    ).scalar_one_or_none()


def find_taxonomy(conn, params: dict):
    return conn.execute(
        text("""
        SELECT id, pnl_line FROM ledger.fee_taxonomy
        WHERE workspace_id=:ws AND channel=:channel AND fee_code=:code"""),
        params,
    ).one_or_none()


def insert_known(conn, params: dict) -> None:
    """A provider-documented fee code with its P&L line; an existing row (perhaps reclassified
    by a person on SCR-032) is left as it is."""
    conn.execute(
        text("""
            INSERT INTO ledger.fee_taxonomy(workspace_id,channel,fee_code,pnl_line)
            VALUES (:ws,:channel,:code,:line) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_unclassified(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ledger.fee_taxonomy(workspace_id,channel,fee_code,pnl_line)
            VALUES (:ws,:channel,:code,'unclassified') ON CONFLICT DO NOTHING"""),
        params,
    )


def get_taxonomy(conn, params: dict):
    return conn.execute(
        text("""
            SELECT id, pnl_line FROM ledger.fee_taxonomy
            WHERE workspace_id=:ws AND channel=:channel AND fee_code=:code"""),
        params,
    ).one()


def insert_fee(conn, params: dict):
    return conn.execute(
        text("""
        INSERT INTO ledger.fee_event(workspace_id,store_id,order_id,external_event_id,event_group,
          fee_code,taxonomy_id,posted_ts,amount,currency,tax_amount,raw_json,raw_payload_id,
          revision_id)
        VALUES (:ws,:store,:order,:ext,:group,:code,:taxonomy,:ts,:amount,:currency,:tax,:raw_json,
          :raw,:rev)
        ON CONFLICT DO NOTHING RETURNING id""").bindparams(bindparam("raw_json", type_=JSONB)),
        params,
    ).scalar_one_or_none()


def ad_account(conn, params: dict):
    return conn.execute(
        text("""
        SELECT id FROM ads.ad_account WHERE workspace_id=:ws AND platform=:platform
          AND external_account_id=:ext"""),
        params,
    ).scalar_one_or_none()


def upsert_spend(conn, params: dict):
    """API spend supersedes CSV spend for the same account x day, never the reverse (rule 15)."""
    return conn.execute(
        text("""
        INSERT INTO ads.ad_spend_day(workspace_id,store_id,day,ad_account_id,platform,level,spend,
          currency,source,built_from_revision_id)
        VALUES (:ws,:store,:day,:account,:platform,'account',:spend,:currency,:source,:rev)
        ON CONFLICT (store_id, day, ad_account_id, level, ad_entity_id, product_master_id)
        DO UPDATE SET spend=EXCLUDED.spend, currency=EXCLUDED.currency, source=EXCLUDED.source,
          restated_at=now(), built_from_revision_id=EXCLUDED.built_from_revision_id, built_at=now()
        WHERE ads.ad_spend_day.source = 'csv_upload' OR EXCLUDED.source = 'api'
        RETURNING 1"""),
        params,
    ).scalar_one_or_none()


async def classify_fee(session, workspace, taxonomy_id, pnl_line: str, actor):
    """SCR-032 classification of one ledger.fee_taxonomy row (called by costing)."""
    return (
        (
            await session.execute(
                text("""
            UPDATE ledger.fee_taxonomy SET pnl_line = :line, classified_at = now(),
              classified_by = :user, revision = revision + 1
            WHERE id = :id AND workspace_id = :ws
            RETURNING id, channel, fee_code, pnl_line, revision, classified_at"""),
                {"line": pnl_line, "user": actor, "id": taxonomy_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )
