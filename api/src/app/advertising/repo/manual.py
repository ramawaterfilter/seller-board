"""Manual ad accounts and their spend days (WP-37, REQ-117; CALC-079). Sync (run_sync); the
spend rows themselves are written by the ledger writer (raw-first, revisioned)."""

from sqlalchemy import text

ACCOUNT = """a.id, a.name, a.platform, a.store_id, a.currency, a.status, a.revision,
  a.external_account_id, a.connector_id, a.legal_entity_id, s.channel, s.name AS store_name"""


def _rows(conn, sql: str, params: dict) -> list[dict]:
    return [dict(r) for r in conn.execute(text(sql), params).mappings()]


def store(conn, workspace, store_id) -> dict | None:
    return (
        conn.execute(
            text("""SELECT id, channel, legal_entity_id, currency, timezone FROM ws.store
                    WHERE id = :id AND workspace_id = :ws AND active"""),
            {"id": store_id, "ws": workspace},
        )
        .mappings()
        .one_or_none()
    )


def accounts(conn, workspace, lock: bool = False) -> list[dict]:
    """Manual accounts by name; `lock` serialises spend writes of the workspace."""
    return _rows(
        conn,
        f"""SELECT {ACCOUNT} FROM ads.ad_account a JOIN ws.store s ON s.id = a.store_id
            WHERE a.workspace_id = :ws AND a.manual ORDER BY lower(a.name)"""
        + (" FOR UPDATE OF a" if lock else ""),
        {"ws": workspace},
    )


def account(conn, workspace, account_id, lock: bool = True) -> dict | None:
    rows = _rows(
        conn,
        f"""SELECT {ACCOUNT} FROM ads.ad_account a JOIN ws.store s ON s.id = a.store_id
            WHERE a.workspace_id = :ws AND a.manual AND a.id = :id"""
        + (" FOR UPDATE OF a" if lock else ""),
        {"ws": workspace, "id": account_id},
    )
    return rows[0] if rows else None


def insert_account(conn, params: dict) -> dict | None:
    """None when the name is taken (ux_ad_account_manual_name)."""
    return (
        conn.execute(
            text("""
            INSERT INTO ads.ad_account(workspace_id,connector_id,platform,spend_source,
              external_account_id,legal_entity_id,currency,timezone,manual,name,store_id)
            VALUES (:ws,:connector,:platform,'connector',:ext,:entity,:currency,:tz,true,:name,
              :store)
            ON CONFLICT DO NOTHING RETURNING id"""),
            params,
        )
        .scalars()
        .one_or_none()
    )


def insert_settlement_account(conn, params: dict) -> None:
    """A store's settlement-fed upload account (WP-23 marketplace uploads): spend_source
    settlement, not manual, so it is hidden from the manual ad-spend screen."""
    conn.execute(
        text("""
            INSERT INTO ads.ad_account(workspace_id,connector_id,platform,spend_source,
              external_account_id,legal_entity_id,currency,timezone,manual,store_id)
            VALUES (:ws,:connector,:platform,'settlement',:ext,:entity,:currency,:tz,false,:store)
            ON CONFLICT DO NOTHING"""),
        params,
    )


def set_status(conn, workspace, account_id, status: str) -> None:
    conn.execute(
        text("""UPDATE ads.ad_account SET status = :status, revision = revision + 1
                WHERE id = :id AND workspace_id = :ws AND manual"""),
        {"status": status, "id": account_id, "ws": workspace},
    )


def days(conn, workspace, account: dict, first, last) -> dict:
    """{day: (source, spend)} of the account's store in [first, last]."""
    rows = conn.execute(
        text("""SELECT day, source, spend FROM ads.ad_spend_day
                WHERE workspace_id = :ws AND ad_account_id = :a AND store_id = :s
                  AND level = 'account' AND day BETWEEN :first AND :last"""),
        {
            "ws": workspace,
            "a": account["id"],
            "s": account["store_id"],
            "first": first,
            "last": last,
        },
    )
    return {r.day: (r.source, r.spend) for r in rows}


def months(conn, workspace) -> list[dict]:
    """Entered months per manual account; a month whose manual days were all cleared is gone."""
    return _rows(
        conn,
        """SELECT a.id AS account_id, a.name AS account_name, a.store_id,
             to_char(d.day, 'YYYY-MM') AS month, d.currency, sum(d.spend) AS total,
             count(*) FILTER (WHERE d.spend > 0 OR d.source = 'api') AS days,
             bool_or(d.source = 'api') AS api,
             bool_or(d.source = 'csv_upload' AND d.spend > 0) AS estimate
           FROM ads.ad_spend_day d
           JOIN ads.ad_account a ON a.id = d.ad_account_id AND a.workspace_id = d.workspace_id
           WHERE d.workspace_id = :ws AND a.manual
           GROUP BY a.id, a.name, a.store_id, to_char(d.day, 'YYYY-MM'), d.currency
           HAVING bool_or(d.source = 'api') OR sum(d.spend) > 0
           ORDER BY month DESC, lower(a.name)""",
        {"ws": workspace},
    )
