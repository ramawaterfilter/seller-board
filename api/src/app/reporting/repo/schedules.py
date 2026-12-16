"""rep.report_schedule rows (WP-11 / WP-25; SCR-111) and the workspace timezone they run in."""

from sqlalchemy import text

SCHED = (
    "id, name, report_code, params, frequency, hour, timezone, format, destination, "
    "destination_ref, "
    "link_expires_at, last_run_at, next_run_at, enabled, revision"
)


async def workspace_timezone(session, workspace) -> str:
    return (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()


async def list_active(session, workspace):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {SCHED} FROM rep.report_schedule WHERE workspace_id = :ws AND deleted_at IS NULL
            ORDER BY name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def insert(session, params: dict):
    """params: ws, name, code, params, freq, hour, tz, fmt, dest, ref, hash, expires, next,
    user."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO rep.report_schedule (workspace_id, name, report_code, params, frequency,
              hour,
              timezone, format, destination, destination_ref, link_token_hash, link_expires_at,
              next_run_at, created_by)
            VALUES (:ws, :name, :code, CAST(:params AS jsonb), :freq, :hour, :tz, :fmt, :dest, :ref,
              :hash,
              :expires, :next, :user) RETURNING {SCHED}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def lock(session, workspace, schedule_id):
    return (
        (
            await session.execute(
                text(f"""
        SELECT {SCHED}, deleted_at FROM rep.report_schedule
        WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                {"id": schedule_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def update(session, workspace, schedule_id, changes: dict):
    sets = ", ".join(f"{k} = :{k}" for k in changes)
    return (
        (
            await session.execute(
                text(f"""
            UPDATE rep.report_schedule SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {SCHED}"""),
                {**changes, "id": schedule_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )


async def soft_delete(session, workspace, schedule_id) -> None:
    await session.execute(
        text("""
            UPDATE rep.report_schedule SET deleted_at = now(), enabled = false,
              link_token_hash = NULL,
              revision = revision + 1, updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
        {"id": schedule_id, "ws": workspace},
    )


async def set_link(session, workspace, schedule_id, token_hash, expires):
    return (
        (
            await session.execute(
                text(f"""
            UPDATE rep.report_schedule SET link_token_hash = :h, link_expires_at = :exp,
              revision = revision + 1, updated_at = now() WHERE id = :id AND workspace_id = :ws
            RETURNING {SCHED}"""),
                {
                    "h": token_hash,
                    "exp": expires,
                    "id": schedule_id,
                    "ws": workspace,
                },
            )
        )
        .mappings()
        .one()
    )


async def lock_due(session, workspace, now):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {SCHED} FROM rep.report_schedule WHERE workspace_id = :ws AND enabled
              AND deleted_at IS NULL AND next_run_at <= :now FOR UPDATE"""),
                {"ws": workspace, "now": now},
            )
        )
        .mappings()
        .all()
    )


async def mark_run(session, workspace, schedule_id, now, next_at) -> None:
    await session.execute(
        text("""
                UPDATE rep.report_schedule SET last_run_at = :now, next_run_at = :next,
                  updated_at = now()
                WHERE id = :id AND workspace_id = :ws"""),
        {
            "now": now,
            "next": next_at,
            "id": schedule_id,
            "ws": workspace,
        },
    )
