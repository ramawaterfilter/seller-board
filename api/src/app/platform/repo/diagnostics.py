"""SQL behind the diagnostics, audit-log and privacy-request endpoints (app.platform.diagnostics).
Filters are bound parameters; only fixed clause literals are appended to the statement."""

from sqlalchemy import text


def _rows(result):
    return [dict(r) for r in result.mappings().all()]


async def now(session):
    return (await session.execute(text("SELECT now()"))).scalar_one()


async def sync_jobs(session, workspace, days: int, state, connector_id) -> list[dict]:
    where, params = "", {"ws": workspace, "days": days}
    if state:
        where += " AND j.state = :state"
        params["state"] = state
    if connector_id:
        where += " AND j.connector_id = :connector"
        params["connector"] = connector_id
    return _rows(
        await session.execute(
            text(f"""
                SELECT j.id, j.connector_id, c.config->>'shop_domain' AS connector_name,
                       c.store_id, s.name AS store_name, j.job_type, j.state, j.queued_at,
                       j.started_at, j.finished_at,
                       floor(EXTRACT(EPOCH FROM j.finished_at - j.started_at))::int
                         AS duration_seconds,
                       j.produced_raw_count AS records, j.error_code
                FROM ing.sync_job j
                JOIN ing.connector c ON c.id = j.connector_id AND c.workspace_id = j.workspace_id
                LEFT JOIN ws.store s ON s.id = c.store_id AND s.workspace_id = j.workspace_id
                WHERE j.workspace_id = :ws AND j.queued_at >= now() - make_interval(days => :days)
                {where}
                ORDER BY j.queued_at DESC LIMIT 100"""),
            params,
        )
    )


async def store_sources(session, workspace) -> list[dict]:
    # Date sources count as the end of that day: day + 1 at 00:00 in the store timezone.
    return _rows(
        await session.execute(
            text("""
                SELECT s.id AS store_id, s.name AS store_name, s.channel, s.timezone,
                  (SELECT max(o.order_ts) FROM ledger.order_header o
                    WHERE o.workspace_id = s.workspace_id AND o.store_id = s.id) AS orders,
                  (SELECT max(f.posted_ts) FROM ledger.fee_event f
                    WHERE f.workspace_id = s.workspace_id AND f.store_id = s.id) AS fees,
                  (SELECT (max(a.day) + 1)::timestamp AT TIME ZONE s.timezone
                     FROM ads.ad_spend_day a
                    WHERE a.workspace_id = s.workspace_id AND a.store_id = s.id) AS ad_spend,
                  (SELECT max(c.last_success_at) FROM ing.connector c
                    WHERE c.workspace_id = s.workspace_id AND c.store_id = s.id) AS connector
                FROM ws.store s WHERE s.workspace_id = :ws AND s.active ORDER BY s.name"""),
            {"ws": workspace},
        )
    )


async def fx_rates_end(session, workspace):
    # Shared reference rates (workspace_id NULL) apply to every workspace; RLS adds them.
    return (
        await session.execute(
            text("""SELECT (max(rate_date) + 1)::timestamp AT TIME ZONE 'UTC'
                        FROM ws.currency_rate
                        WHERE workspace_id = :ws OR workspace_id IS NULL"""),
            {"ws": workspace},
        )
    ).scalar_one()


async def audit_entries(session, workspace, limit: int, entity_type, before_id) -> list[dict]:
    """Up to limit + 1 rows, newest first, so the caller can tell whether more exist."""
    where, params = "", {"ws": workspace, "limit": limit + 1}
    if entity_type:
        where += " AND a.entity_type = :entity_type"
        params["entity_type"] = entity_type
    if before_id:
        where += " AND a.id < :before_id"
        params["before_id"] = before_id
    return _rows(
        await session.execute(
            text(f"""
                SELECT a.id, a.occurred_at, a.action, a.entity_type, a.entity_id,
                       u.email AS actor_email, a.actor_kind, a.before, a.after, a.trace_id
                FROM platform.audit_log a LEFT JOIN ws."user" u ON u.id = a.actor_user_id
                WHERE a.workspace_id = :ws {where}
                ORDER BY a.id DESC LIMIT :limit"""),
            params,
        )
    )


async def privacy_requests(session, workspace) -> list[dict]:
    return _rows(
        await session.execute(
            text("""
                SELECT entity_id AS id, after->>'kind' AS kind, after->>'note' AS note,
                       occurred_at AS requested_at, after->>'due_by' AS due_by
                FROM platform.audit_log a
                WHERE workspace_id = :ws AND entity_type = 'privacy_request'
                ORDER BY a.id DESC"""),
            {"ws": workspace},
        )
    )
