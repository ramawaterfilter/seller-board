"""SQL of the synthetic demo seed (F-A07 safe demo mode): the entities, stores, disconnected
connectors, ad accounts, fee taxonomy, catalogue, COGS batches and manual FX rates the demo
facts are written against. Every insert is ON CONFLICT DO NOTHING, so a top-up is idempotent."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


def insert_legal_entity(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ws.legal_entity(id,workspace_id,name,country)
            VALUES (:id,:ws,:name,:country)
            ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_store(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone,
              legal_entity_id,tax_basis)
            VALUES (:id,:ws,:name,'shopify',:market,:currency,:tz,:entity,:basis)
            ON CONFLICT DO NOTHING"""),
        params,
    )


def set_store_tax_basis(conn, params: dict) -> None:
    conn.execute(
        text("UPDATE ws.store SET tax_basis=:basis WHERE id=:id AND workspace_id=:ws"), params
    )


def insert_connector(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ing.connector(id,workspace_id,store_id,connector_code,mode,status,
              api_version,config,credential_ref)
            VALUES (:id,:ws,:store,'CON-05','read','disconnected','2026-07',:config,:ref)
            ON CONFLICT DO NOTHING""").bindparams(bindparam("config", type_=JSONB)),
        params,
    )


def insert_ad_account(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ads.ad_account(workspace_id,connector_id,platform,spend_source,
              external_account_id,legal_entity_id,currency,timezone)
            VALUES (:ws,:connector,'meta_ads','connector',:ext,:entity,:currency,:tz)
            ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_fee_taxonomy(conn, params: dict) -> None:
    conn.execute(
        text("""
                INSERT INTO ledger.fee_taxonomy(workspace_id,channel,fee_code,pnl_line,
                  classified_at)
                VALUES (:ws,'shopify',:code,:line,now()) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_product(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO cost.product(id,workspace_id,internal_sku,title,tags) VALUES
            (:id,:ws,:sku,:title,:tags) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_variant(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO cost.product_variant(id,workspace_id,product_id,variant_sku) VALUES
            (:id,:ws,:product,:sku) ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_sku_map(conn, params: dict) -> None:
    conn.execute(
        text("""
                INSERT INTO cost.sku_map(workspace_id,store_id,variant_id,channel_sku,matched_by)
                VALUES (:ws,:store,:variant,:sku,'sku') ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_cost_batch(conn, params: dict) -> None:
    conn.execute(
        text("""
                INSERT INTO cost.cost_batch(id,workspace_id,variant_id,method,receipt_date,
                  unit_cost,currency,source,comment)
                VALUES (:id,:ws,:variant,'period',:day,:cost,'INR','manual','SYNTH quarterly batch')
                ON CONFLICT DO NOTHING"""),
        params,
    )


def insert_currency_rate(conn, params: dict) -> None:
    conn.execute(
        text("""
                INSERT INTO ws.currency_rate(workspace_id,base,quote,rate_date,rate,source)
                VALUES (:ws,:base,'INR',:day,:rate,'manual') ON CONFLICT DO NOTHING"""),
        params,
    )


def set_workspace(conn, params: dict) -> None:
    """Row-level security GUC for the seeding transaction."""
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), params)
