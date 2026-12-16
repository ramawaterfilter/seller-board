"""profit.target and profit.target_lock SQL (WP-36, REQ-082), plus the two ws lookups the
target scope check needs. `key` is the scope / version parameter dict built by the service."""

from sqlalchemy import text

KEY = """workspace_id = :ws AND scope_type = :kind
  AND legal_entity_id IS NOT DISTINCT FROM CAST(:entity AS uuid)
  AND channel_code IS NOT DISTINCT FROM CAST(:channel AS text)
  AND store_id IS NULL AND salesperson_id IS NULL AND territory_id IS NULL
  AND period_grain = 'month' AND version = :version"""


def fiscal_start(conn, workspace) -> int:
    return conn.execute(
        text("SELECT fiscal_year_start_month FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
    ).scalar_one()


def entity_exists(conn, workspace, entity_id) -> bool:
    return bool(
        conn.execute(
            text("SELECT 1 FROM ws.legal_entity WHERE id = :id AND workspace_id = :ws"),
            {"id": entity_id, "ws": workspace},
        ).first()
    )


def channel_exists(conn, code: str) -> bool:
    return bool(conn.execute(text("SELECT 1 FROM ws.channel WHERE code = :c"), {"c": code}).first())


def targets(conn, key: dict, months: list[str]):
    return conn.execute(
        text(f"""SELECT id, metric_code, period_key, target_value, currency, revision
                 FROM profit.target WHERE {KEY} AND period_key = ANY(:months)"""),
        key | {"months": months},
    ).mappings()


def locked(conn, workspace, year: int, version: str) -> bool:
    return bool(
        conn.execute(
            text("""SELECT 1 FROM profit.target_lock
                    WHERE workspace_id = :ws AND fiscal_year = :y AND version = :v"""),
            {"ws": workspace, "y": str(year), "v": version},
        ).first()
    )


def insert(conn, params: dict) -> int:
    return conn.execute(
        text("""INSERT INTO profit.target(workspace_id, scope_type, legal_entity_id, channel_code,
                  metric_code, period_grain, period_key, version, target_value, currency,
                  created_by)
                VALUES (:ws, :kind, :entity, :channel, :metric, 'month', :pk, :version, :value,
                        :currency, :user)
                ON CONFLICT DO NOTHING"""),
        params,
    ).rowcount


def lock_row(conn, params: dict):
    return conn.execute(
        text(f"""SELECT id, revision FROM profit.target
                 WHERE {KEY} AND metric_code = :metric AND period_key = :pk FOR UPDATE"""),
        params,
    ).first()


def update(conn, target_id, value, currency) -> None:
    conn.execute(
        text("""UPDATE profit.target SET target_value = :value, currency = :currency,
                  updated_at = now(), revision = revision + 1 WHERE id = :id"""),
        {"id": target_id, "value": value, "currency": currency},
    )


def insert_lock(conn, workspace, year: int, version: str, user_id) -> None:
    conn.execute(
        text("""INSERT INTO profit.target_lock(workspace_id, fiscal_year, version, locked_by)
                VALUES (:ws, :y, :v, :u) ON CONFLICT DO NOTHING"""),
        {"ws": workspace, "y": str(year), "v": version, "u": user_id},
    )
