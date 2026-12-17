"""ws.period rows (REQ-174; spec §3.2, §4.3): months per store (store_id set; migration 0031).
Workspace-level rows (store_id NULL, migration 0029) stay readable and count as closed for every
store. Synchronous (Connection); the service calls these through AsyncSession.run_sync."""

from sqlalchemy import text

COLUMNS = ", ".join(
    ("p.id", "p.store_id", "s.name AS store_name", "p.period_key", "p.grain", "p.starts_at")
    + ("p.ends_at", "p.is_closed", "p.closed_at", "p.closed_by", "p.close_hash", "p.revision")
)
FROM = "ws.period p LEFT JOIN ws.store s ON s.id = p.store_id"
MONTHS = "p.workspace_id = :ws AND p.grain = 'month'"
# the period's own store, or every store for a workspace-level row
SCOPE = "(CAST(:store AS uuid) IS NULL OR p.store_id IS NULL OR p.store_id = CAST(:store AS uuid))"


def _one(conn, sql: str, params: dict) -> dict | None:
    row = conn.execute(text(sql), params).mappings().one_or_none()
    return dict(row) if row else None


def list_for(conn, workspace, store=None) -> list[dict]:
    rows = conn.execute(
        text(f"""SELECT {COLUMNS} FROM {FROM} WHERE {MONTHS}
                 AND (CAST(:store AS uuid) IS NULL OR p.store_id = CAST(:store AS uuid))
                 ORDER BY p.period_key DESC, s.name NULLS FIRST"""),
        {"ws": workspace, "store": store},
    ).mappings()
    return [dict(r) for r in rows]


def store(conn, workspace, store_id) -> dict | None:
    return _one(
        conn,
        "SELECT id, name, timezone FROM ws.store WHERE workspace_id = :ws AND id = :id",
        {"ws": workspace, "id": store_id},
    )


def timezones(conn, workspace) -> tuple[str, list[str]]:
    """The workspace timezone and every active store's (workspace-level rows)."""
    params = {"ws": workspace}
    own = conn.execute(text("SELECT timezone FROM ws.workspace WHERE id = :ws"), params)
    stores = conn.execute(
        text("SELECT DISTINCT timezone FROM ws.store WHERE workspace_id = :ws AND active"), params
    )
    return own.scalar_one(), list(stores.scalars())


def insert(conn, params: dict) -> tuple[dict, bool]:
    """Idempotent: (the store's month row, whether it was created now)."""
    created = conn.execute(
        text("""INSERT INTO ws.period
                  (workspace_id, store_id, grain, period_key, starts_at, ends_at)
                VALUES (:ws, :store, 'month', :key, :starts, :ends)
                ON CONFLICT ON CONSTRAINT ux_period_key DO NOTHING RETURNING id"""),
        params,
    ).scalar_one_or_none()
    row = _one(
        conn,
        f"""SELECT {COLUMNS} FROM {FROM} WHERE {MONTHS} AND p.store_id = :store
            AND p.period_key = :key""",
        params,
    )
    return row, created is not None


def lock(conn, workspace, period_id) -> dict | None:
    return _one(
        conn,
        f"SELECT {COLUMNS} FROM {FROM} WHERE {MONTHS} AND p.id = :id FOR UPDATE OF p",
        {"ws": workspace, "id": period_id},
    )


def get(conn, workspace, period_id) -> dict | None:
    return _one(
        conn,
        f"SELECT {COLUMNS} FROM {FROM} WHERE {MONTHS} AND p.id = :id",
        {"ws": workspace, "id": period_id},
    )


def closed_keys(conn, workspace, store=None) -> list[str]:
    """Closed month keys of the store (None: of any store), ascending."""
    return list(
        conn.execute(
            text(f"""SELECT DISTINCT p.period_key FROM ws.period p
                     WHERE {MONTHS} AND p.is_closed AND {SCOPE} ORDER BY 1"""),
            {"ws": workspace, "store": store},
        ).scalars()
    )


def closed_hit(conn, workspace, store, first, last) -> dict | None:
    """The first closed month of the store (None: any store) in [first, last] (ws.closed_month_hit,
    migration 0031) with the suggested month and the store, else None."""
    return _one(
        conn,
        "SELECT * FROM ws.closed_month_hit(:ws, CAST(:store AS uuid), :first, :last)",
        {"ws": workspace, "store": store, "first": first, "last": last},
    )


def later_closed(conn, workspace, store, key: str) -> str | None:
    """A later closed month that shares the row's scope (for a workspace-level row: any)."""
    return conn.execute(
        text(f"""SELECT min(p.period_key) FROM ws.period p
                 WHERE {MONTHS} AND p.is_closed AND p.period_key > :k AND {SCOPE}"""),
        {"ws": workspace, "store": store, "k": key},
    ).scalar_one()


def close(conn, workspace, period_id, user, close_hash: str) -> dict:
    conn.execute(
        text(f"""UPDATE ws.period p SET is_closed = true, closed_at = now(), closed_by = :user,
                   close_hash = :hash, revision = revision + 1 WHERE {MONTHS} AND p.id = :id"""),
        {"ws": workspace, "id": period_id, "user": user, "hash": close_hash},
    )
    return get(conn, workspace, period_id)


def reopen(conn, workspace, period_id) -> dict:
    """The close evidence (time, person, hash) stays in platform.audit_log."""
    conn.execute(
        text(f"""UPDATE ws.period p SET is_closed = false, closed_at = NULL, closed_by = NULL,
                   close_hash = NULL, revision = revision + 1 WHERE {MONTHS} AND p.id = :id"""),
        {"ws": workspace, "id": period_id},
    )
    return get(conn, workspace, period_id)
