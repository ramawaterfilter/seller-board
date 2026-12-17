"""ws.period rows (REQ-174; spec §3.2, §4.3): workspace-level months. Synchronous (Connection);
the service calls these through AsyncSession.run_sync."""

from sqlalchemy import text

COLUMNS = ", ".join(
    ("id", "period_key", "grain", "starts_at", "ends_at", "is_closed", "closed_at", "closed_by")
    + ("close_hash", "revision")
)
MONTHS = "workspace_id = :ws AND store_id IS NULL AND grain = 'month'"


def list_for(conn, workspace) -> list[dict]:
    rows = conn.execute(
        text(f"SELECT {COLUMNS} FROM ws.period WHERE {MONTHS} ORDER BY period_key DESC"),
        {"ws": workspace},
    ).mappings()
    return [dict(r) for r in rows]


def timezones(conn, workspace) -> tuple[str, list[str]]:
    """The workspace timezone and every active store's."""
    params = {"ws": workspace}
    own = conn.execute(text("SELECT timezone FROM ws.workspace WHERE id = :ws"), params)
    stores = conn.execute(
        text("SELECT DISTINCT timezone FROM ws.store WHERE workspace_id = :ws AND active"), params
    )
    return own.scalar_one(), list(stores.scalars())


def insert(conn, params: dict) -> tuple[dict, bool]:
    """Idempotent: (the month row, whether it was created now)."""
    created = conn.execute(
        text("""INSERT INTO ws.period (workspace_id, grain, period_key, starts_at, ends_at)
                VALUES (:ws, 'month', :key, :starts, :ends)
                ON CONFLICT ON CONSTRAINT ux_period_key DO NOTHING RETURNING id"""),
        params,
    ).scalar_one_or_none()
    return dict(
        conn.execute(
            text(f"SELECT {COLUMNS} FROM ws.period WHERE {MONTHS} AND period_key = :key"), params
        )
        .mappings()
        .one()
    ), created is not None


def lock(conn, workspace, period_id) -> dict | None:
    row = (
        conn.execute(
            text(f"SELECT {COLUMNS} FROM ws.period WHERE {MONTHS} AND id = :id FOR UPDATE"),
            {"ws": workspace, "id": period_id},
        )
        .mappings()
        .one_or_none()
    )
    return dict(row) if row else None


def get(conn, workspace, period_id) -> dict | None:
    row = (
        conn.execute(
            text(f"SELECT {COLUMNS} FROM ws.period WHERE {MONTHS} AND id = :id"),
            {"ws": workspace, "id": period_id},
        )
        .mappings()
        .one_or_none()
    )
    return dict(row) if row else None


def closed_keys(conn, workspace) -> list[str]:
    return list(
        conn.execute(
            text(f"SELECT period_key FROM ws.period WHERE {MONTHS} AND is_closed ORDER BY 1"),
            {"ws": workspace},
        ).scalars()
    )


def later_closed(conn, workspace, key: str) -> str | None:
    return conn.execute(
        text(
            f"SELECT min(period_key) FROM ws.period WHERE {MONTHS} AND is_closed"
            " AND period_key > :k"
        ),
        {"ws": workspace, "k": key},
    ).scalar_one()


def close(conn, workspace, period_id, user, close_hash: str) -> dict:
    return dict(
        conn.execute(
            text(f"""UPDATE ws.period SET is_closed = true, closed_at = now(), closed_by = :user,
                       close_hash = :hash, revision = revision + 1
                     WHERE {MONTHS} AND id = :id RETURNING {COLUMNS}"""),
            {"ws": workspace, "id": period_id, "user": user, "hash": close_hash},
        )
        .mappings()
        .one()
    )


def reopen(conn, workspace, period_id) -> dict:
    """The close evidence (time, person, hash) stays in platform.audit_log."""
    return dict(
        conn.execute(
            text(f"""UPDATE ws.period SET is_closed = false, closed_at = NULL, closed_by = NULL,
                       close_hash = NULL, revision = revision + 1
                     WHERE {MONTHS} AND id = :id RETURNING {COLUMNS}"""),
            {"ws": workspace, "id": period_id},
        )
        .mappings()
        .one()
    )
