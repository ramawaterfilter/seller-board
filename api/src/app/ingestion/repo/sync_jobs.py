"""ing.sync_job: the Postgres job queue (REQ-123, ADR-001). Manual jobs are queued by the API,
scheduled ones by the worker; the cross-workspace queue functions (`ing.due_sync_connectors`,
`ing.fail_stale_sync_jobs`, `ing.claim_sync_job`) are SECURITY DEFINER (migration 0024) and run
without a workspace session. Every other statement runs as app_rw under RLS."""

from sqlalchemy import text


# ---- queue functions (no workspace is set: the definer function spans workspaces) ----------
async def queue_call(database, sql: str, params: dict | None = None) -> list:
    """A queue function call; no workspace is set (the definer function spans workspaces)."""
    async with database.sessions.begin() as session:
        return list((await session.execute(text(sql), params or {})).mappings().all())


async def due_connectors(database, interval_minutes) -> list:
    return await queue_call(
        database,
        "SELECT * FROM ing.due_sync_connectors(make_interval(mins => :m))",
        {"m": interval_minutes},
    )


async def fail_stale(database, stale_seconds) -> int:
    return (
        await queue_call(
            database,
            "SELECT ing.fail_stale_sync_jobs(make_interval(secs => :s)) AS n",
            {"s": stale_seconds},
        )
    )[0]["n"]


async def claim(database) -> list:
    return await queue_call(database, "SELECT * FROM ing.claim_sync_job()")


# ---- per-workspace statements ---------------------------------------------------------------
async def fail_interrupted(session, connector_id, stale) -> None:
    await session.execute(
        text("""UPDATE ing.sync_job SET state='failed',error_code='SYNC_INTERRUPTED',
            finished_at=now() WHERE connector_id=:id AND state IN ('queued','running')
              AND queued_at<now()-CAST(:stale AS interval)"""),
        {"id": connector_id, "stale": stale},
    )


async def has_active(session, connector_id) -> bool:
    return (
        await session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM ing.sync_job WHERE connector_id=:id "
                "AND state IN ('queued','running'))"
            ),
            {"id": connector_id},
        )
    ).scalar_one()


async def insert_manual(session, job_id, workspace, connector_id, trace, user: str):
    """-> job id, or None when a scheduled sync was queued meanwhile (ux_shopify_sync_active)."""
    return (
        await session.execute(
            text(
                "INSERT INTO ing.sync_job(id,workspace_id,connector_id,trace_id,params) "
                "VALUES (:id,:ws,:connector,:trace,"
                "jsonb_build_object('requested_by',CAST(:user AS text),'trigger','manual')) "
                "ON CONFLICT DO NOTHING RETURNING id"
            ),
            {
                "id": job_id,
                "ws": workspace,
                "connector": connector_id,
                "trace": trace,
                "user": user,
            },
        )
    ).scalar_one_or_none()


async def insert_scheduled(session, job_id, workspace, connector_id, trace, user: str):
    """-> job id, or None when a manual sync was queued meanwhile (ux_shopify_sync_active)."""
    return (
        await session.execute(
            text("""INSERT INTO ing.sync_job(id,workspace_id,connector_id,job_type,
                      trace_id,params) VALUES (:id,:ws,:c,'shopify.scheduled',:trace,
                      jsonb_build_object('requested_by',CAST(:u AS text),'trigger','schedule'))
                      ON CONFLICT DO NOTHING RETURNING id"""),
            {"id": job_id, "ws": workspace, "c": connector_id, "trace": trace, "u": user},
        )
    ).scalar_one_or_none()


async def recent(session, connector_id):
    return (
        (
            await session.execute(
                text("""SELECT id,state,queued_at,started_at,finished_at,
          produced_raw_count,error_code,params FROM ing.sync_job WHERE connector_id=:id
          ORDER BY queued_at DESC LIMIT 10"""),
                {"id": connector_id},
            )
        )
        .mappings()
        .all()
    )


async def mark_running(session, job_id) -> None:
    await session.execute(
        text("UPDATE ing.sync_job SET state='running',started_at=now() WHERE id=:id"),
        {"id": job_id},
    )


async def add_produced(session, workspace, job_id, count: int, stream: str) -> None:
    await session.execute(
        text("""UPDATE ing.sync_job SET produced_raw_count=produced_raw_count+:n,
          params=params || jsonb_build_object('stream',CAST(:stream AS text))
          WHERE id=:id AND workspace_id=:ws"""),
        {"n": count, "stream": stream, "id": job_id, "ws": workspace},
    )


async def finish(session, workspace, job_id, state: str, error: str | None) -> None:
    """Only an open job; one already swept as SYNC_INTERRUPTED keeps that outcome."""
    await session.execute(
        text("""UPDATE ing.sync_job SET state=:state,finished_at=now(),error_code=:err
          WHERE id=:id AND workspace_id=:ws AND state IN ('queued','running')"""),
        {"state": state, "err": error, "id": job_id, "ws": workspace},
    )


async def fail_no_requester(session, workspace, job_id) -> None:
    await session.execute(
        text("""UPDATE ing.sync_job SET state='failed',error_code='SYNC_NO_REQUESTER',
                  finished_at=now() WHERE id=:id AND workspace_id=:ws"""),
        {"id": job_id, "ws": workspace},
    )


async def outcome(session, job_id):
    """-> (state, error_code)."""
    return (
        await session.execute(
            text("SELECT state, error_code FROM ing.sync_job WHERE id=:id"), {"id": job_id}
        )
    ).one()
