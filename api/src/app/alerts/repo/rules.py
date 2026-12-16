"""alert.alert_rule rows (WP-17; SCR-077): stored overrides of the engine defaults, plus the
active users who can be chosen as recipients."""

from sqlalchemy import text


def stored(conn, workspace):
    return conn.execute(
        text("SELECT * FROM alert.alert_rule WHERE workspace_id = :ws"), {"ws": workspace}
    ).mappings()


async def active_users(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT DISTINCT u.id, u.display_name FROM ws.permission_scope p
            JOIN ws."user" u ON u.id = p.user_id
            WHERE p.workspace_id = :ws AND u.status = 'active' ORDER BY u.display_name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def lock_revision(session, workspace, rule_type):
    """The stored row's revision (locked), or None while the rule is still the default."""
    return (
        await session.execute(
            text("""
            SELECT revision FROM alert.alert_rule WHERE workspace_id = :ws AND rule_type = :t
            FOR UPDATE"""),
            {"ws": workspace, "t": rule_type},
        )
    ).scalar_one_or_none()


async def insert_default(session, params: dict) -> None:
    """params: ws, t, c, p, params (JSON text); revision 0."""
    await session.execute(
        text("""
                INSERT INTO alert.alert_rule (workspace_id, rule_type, category, priority, params,
                  revision)
                VALUES (:ws, :t, :c, :p, CAST(:params AS jsonb), 0)"""),
        params,
    )


async def update(session, workspace, rule_type, changes: dict) -> None:
    """changes: column -> value; params as JSON text."""
    sets = ", ".join(
        f"{k} = CAST(:{k} AS jsonb)" if k == "params" else f"{k} = :{k}" for k in changes
    )
    await session.execute(
        text(f"""
            UPDATE alert.alert_rule SET {sets}, revision = revision + 1, updated_at = now()
            WHERE workspace_id = :ws AND rule_type = :t"""),
        {**changes, "ws": workspace, "t": rule_type},
    )
