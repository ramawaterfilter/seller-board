"""alert.alert rows (WP-17; SCR-076): list, resolve, and the dedup-aware raise / auto-clear of
the checks run. Async functions take an AsyncSession, sync ones a run_sync connection."""

from sqlalchemy import text


async def list_alerts(session, workspace, status, priority, rule_type):
    return (
        (
            await session.execute(
                text("""
            SELECT a.id, a.rule_type, a.priority, a.description, a.comment, a.raised_at,
                   a.resolved_at, a.delivered, a.revision, a.entity_ref, s.name AS store,
                   v.variant_sku AS sku
            FROM alert.alert a LEFT JOIN ws.store s ON s.id = a.store_id
            LEFT JOIN cost.product_variant v ON v.id = a.variant_id
            WHERE a.workspace_id = :ws
              AND (:status = 'all' OR (:status = 'open') = (a.resolved_at IS NULL))
              AND (:priority = '' OR a.priority = :priority)
              AND (:type = '' OR a.rule_type = :type)
            ORDER BY (a.resolved_at IS NULL) DESC, a.priority, a.raised_at DESC LIMIT 500"""),
                {"ws": workspace, "status": status, "priority": priority, "type": rule_type},
            )
        )
        .mappings()
        .all()
    )


async def workspace_timezone(session, workspace) -> str:
    return (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()


async def open_counts(session, workspace):
    """(rule_type, priority, count) of open alerts."""
    return (
        await session.execute(
            text("""
            SELECT rule_type, priority, count(*) FROM alert.alert
            WHERE workspace_id = :ws AND resolved_at IS NULL GROUP BY 1, 2"""),
            {"ws": workspace},
        )
    ).all()


async def lock(session, workspace, alert_id):
    return (
        (
            await session.execute(
                text("""
            SELECT revision, resolved_at FROM alert.alert WHERE id = :id AND workspace_id = :ws
            FOR UPDATE"""),
                {"id": alert_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def resolve(session, workspace, alert_id, user_id, comment) -> None:
    await session.execute(
        text("""
            UPDATE alert.alert SET resolved_at = now(), resolved_by = :user, comment = :c,
              revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"user": user_id, "c": comment, "id": alert_id, "ws": workspace},
    )


async def resolve_all(session, workspace, user_id, comment, rule_type) -> int:
    return (
        await session.execute(
            text("""
            UPDATE alert.alert SET resolved_at = now(), resolved_by = :user, comment = :c,
              revision = revision + 1
            WHERE workspace_id = :ws AND resolved_at IS NULL
              AND (CAST(:t AS text) IS NULL OR rule_type = :t)"""),
            {"user": user_id, "c": comment, "ws": workspace, "t": rule_type},
        )
    ).rowcount


def recent_hashes(conn, workspace, since):
    """(dedup_hash, last raised_at) of open alerts and of alerts raised after `since`."""
    return conn.execute(
        text("""
            SELECT dedup_hash, max(raised_at) FROM alert.alert WHERE workspace_id = :ws
              AND (resolved_at IS NULL OR raised_at > :since) GROUP BY 1"""),
        {"ws": workspace, "since": since},
    ).all()


def insert(conn, params: dict) -> int:
    """params: ws, rule, type, priority, store, variant, entity, hash, description, now,
    delivered. Returns 1 when raised, 0 when an open alert with the hash exists."""
    return conn.execute(
        text("""
                INSERT INTO alert.alert (workspace_id, rule_id, rule_type, priority, store_id,
                  variant_id, entity_ref, dedup_hash, description, raised_at, delivered)
                VALUES (:ws, :rule, :type, :priority, :store, :variant, CAST(:entity AS jsonb),
                  :hash, :description, :now, CAST(:delivered AS jsonb))
                ON CONFLICT (workspace_id, dedup_hash) WHERE resolved_at IS NULL DO NOTHING"""),
        params,
    ).rowcount


def clear_resolved(conn, workspace, now, types: list, current: list, stores=None) -> int:
    """Resolve open alerts of `types` whose hash is no longer among the current findings.
    `stores` (a run filtered to some stores): only alerts of those stores; alerts without a
    store, and other stores' alerts, wait for an unfiltered run (their conditions were not
    checked)."""
    return conn.execute(
        text("""
        UPDATE alert.alert SET resolved_at = :now, comment = coalesce(comment, 'Condition cleared'),
          revision = revision + 1
        WHERE workspace_id = :ws AND resolved_at IS NULL AND rule_type = ANY(:types)
          AND NOT (dedup_hash = ANY(:current))
          AND (NOT CAST(:scoped AS boolean) OR store_id = ANY(:stores))"""),
        {
            "ws": workspace,
            "now": now,
            "types": types,
            "current": current,
            "scoped": stores is not None,
            "stores": list(stores or []),
        },
    ).rowcount
