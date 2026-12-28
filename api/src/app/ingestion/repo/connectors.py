"""ing.connector rows (CON-05 Shopify connections): reads, config, status, store link, sync
cursor and webhook-driven state. The webhook lookup is the only read without a workspace (RLS
admits it through the `app.webhook_connector` GUC; the HMAC is checked before any write)."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB


async def list_permitted(session, workspace, user_id):
    return (
        (
            await session.execute(
                text("""
            SELECT c.* FROM ing.connector c WHERE c.workspace_id=:ws
              AND c.config->>'manual_ad_spend' IS NULL
              AND c.config->>'manual_marketplace_upload' IS NULL AND EXISTS (
              SELECT 1 FROM ws.permission_scope p WHERE p.workspace_id=c.workspace_id
                AND p.user_id=:user AND p.function_code IN ('*','connectors.manage')
                AND p.product_scope='*'
                AND p.market_scope IN ('*','country:'||(c.config->>'country'))
                AND (p.expires_at IS NULL OR p.expires_at>now()))
            ORDER BY c.created_at,c.id
        """),
                {"ws": workspace, "user": user_id},
            )
        )
        .mappings()
        .all()
    )


async def demo_mode(session, workspace) -> bool:
    return (
        await session.execute(
            text("SELECT demo_mode FROM ws.workspace WHERE id=:ws"), {"ws": workspace}
        )
    ).scalar_one()


async def get(session, workspace, connector_id, *, lock=False):
    return (
        (
            await session.execute(
                text(
                    # hidden rows (manual ad spend, marketplace uploads) are no connection:
                    # 404, not a 500
                    "SELECT * FROM ing.connector WHERE id=:id AND workspace_id=:ws"
                    " AND config->>'manual_ad_spend' IS NULL"
                    " AND config->>'manual_marketplace_upload' IS NULL"
                    + (" FOR UPDATE" if lock else "")
                ),
                {"id": connector_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def insert(session, connector_id, workspace, version, config: dict, ref: str) -> None:
    await session.execute(
        text("""
                INSERT INTO ing.connector(id,workspace_id,connector_code,api_version,
                  config,credential_ref)
                VALUES (:id,:ws,'CON-05',:version,:config,:ref)
            """).bindparams(bindparam("config", type_=JSONB)),
        {
            "id": connector_id,
            "ws": workspace,
            "version": version,
            "config": config,
            "ref": ref,
        },
    )


async def record_check_error(session, connector_id, code: str) -> None:
    await session.execute(
        text("""UPDATE ing.connector SET last_error=:err,last_error_at=now(),
              status=CASE WHEN :err='CONNECTOR_REVOKED' THEN 'revoked' ELSE status END
              ,revoked_at=CASE WHEN :err='CONNECTOR_REVOKED' THEN now() ELSE revoked_at END
              WHERE id=:id"""),
        {"err": code, "id": connector_id},
    )


async def set_status(session, connector_id, status: str) -> None:
    await session.execute(
        text("""UPDATE ing.connector SET status=:status,revision=revision+1,
          updated_at=now() WHERE id=:id"""),
        {"status": status, "id": connector_id},
    )


async def store_for_link(session, workspace, store_id, connector_id):
    """The store a connection may feed, and whether another connection already feeds it."""
    return (
        (
            await session.execute(
                text("""SELECT channel, legal_entity_id, market,
                          EXISTS (SELECT 1 FROM ing.connector c
                                  WHERE c.store_id = :s AND c.id <> :id
                                  AND c.workspace_id = :ws) AS taken
                        FROM ws.store WHERE id = :s AND workspace_id = :ws AND active"""),
                {"s": store_id, "ws": workspace, "id": connector_id},
            )
        )
        .mappings()
        .one_or_none()
    )


async def link_store(session, workspace, connector_id, store_id) -> None:
    await session.execute(
        text("""UPDATE ing.connector SET store_id = :s, revision = revision + 1,
                    updated_at = now()
                    WHERE id = :id AND workspace_id = :ws"""),
        {"s": store_id, "id": connector_id, "ws": workspace},
    )


async def update_config(session, workspace, connector_id, config: dict) -> None:
    await session.execute(
        text("""
        UPDATE ing.connector SET config=:config,status='connected',last_error=NULL,
          revoked_at=NULL,updated_at=now(),revision=revision+1 WHERE id=:id AND workspace_id=:ws
    """).bindparams(bindparam("config", type_=JSONB)),
        {"config": config, "id": connector_id, "ws": workspace},
    )


async def advance_cursor(session, workspace, connector_id, newest) -> None:
    await session.execute(
        text("""UPDATE ing.connector
                  SET sync_cursor = GREATEST(COALESCE(sync_cursor, :n), :n), sync_due = false,
                      config = config - 'full_window'
                  WHERE id = :id AND workspace_id = :ws"""),
        {"n": newest, "id": connector_id, "ws": workspace},
    )


async def request_full_window(session, workspace, connector_id) -> None:
    """Next successful sync also re-reads the first-run window (orders of the last 60 days); the
    cursor is kept so changes to older orders are not lost. Cleared by advance_cursor."""
    await session.execute(
        text("""UPDATE ing.connector SET config = config || '{"full_window": true}'::jsonb
                WHERE id = :id AND workspace_id = :ws"""),
        {"id": connector_id, "ws": workspace},
    )


async def record_sync_error(session, workspace, connector_id, error: str) -> None:
    await session.execute(
        text("""UPDATE ing.connector SET last_error_at=now(),last_error=:err,
              status=CASE WHEN :err='CONNECTOR_REVOKED' THEN 'revoked' ELSE status END,
              revoked_at=CASE WHEN :err='CONNECTOR_REVOKED' THEN now() ELSE revoked_at END,
              updated_at=now() WHERE id=:id AND workspace_id=:ws"""),
        {"err": error, "id": connector_id, "ws": workspace},
    )


async def record_sync_success(session, workspace, connector_id) -> None:
    await session.execute(
        text("""UPDATE ing.connector SET last_success_at=now(),last_error=NULL,
              updated_at=now() WHERE id=:id AND workspace_id=:ws AND status='connected'"""),
        {"id": connector_id, "ws": workspace},
    )


# ---- webhooks (no workspace session yet: the connector is looked up by id) -----------------
async def webhook_connector(session, connector_id):
    await session.execute(
        text("SELECT set_config('app.webhook_connector', :c, true)"), {"c": str(connector_id)}
    )
    return (
        (
            await session.execute(
                text("SELECT * FROM ing.connector WHERE id = :c"), {"c": connector_id}
            )
        )
        .mappings()
        .one_or_none()
    )


async def revoke(session, workspace, connector_id) -> None:
    await session.execute(
        text("""UPDATE ing.connector SET status = 'revoked', revoked_at = now(), last_error = 'CONNECTOR_REVOKED',
                        last_error_at = now(), updated_at = now() WHERE id = :c AND workspace_id = :ws"""),  # noqa: E501
        {"c": connector_id, "ws": workspace},
    )


async def mark_sync_due(session, workspace, connector_id) -> None:
    await session.execute(
        text("UPDATE ing.connector SET sync_due = true WHERE id = :c AND workspace_id = :ws"),
        {"c": connector_id, "ws": workspace},
    )


def insert_manual_ads(conn, params: dict) -> None:
    """The workspace's manual ad-spend source (WP-37): no store, no credential, never synced.
    connector_code / mode are the only values the 0003 CHECKs allow (as the demo seeder)."""
    conn.execute(
        text("""
            INSERT INTO ing.connector(id,workspace_id,connector_code,mode,status,api_version,
              config,credential_ref)
            VALUES (:id,:ws,'CON-05','read','disconnected','manual',
              '{"manual_ad_spend": true}'::jsonb,:ref)
            ON CONFLICT DO NOTHING"""),
        params,
    )
