"""rep.export rows (WP-11 / WP-25; SCR-110) and the signed-link lookup on rep.report_schedule."""

from sqlalchemy import text


async def insert(session, params: dict):
    """params: ws, code, params (JSON text), fmt, schedule, rows, name, ctype, content, sha,
    user, expires. Returns the new export id."""
    return (
        await session.execute(
            text("""
        INSERT INTO rep.export (workspace_id, report_code, params, format, schedule_id, rows,
          file_name,
          content_type, content, sha256, created_by, expires_at)
        VALUES (:ws, :code, CAST(:params AS jsonb), :fmt, :schedule, :rows, :name, :ctype, :content,
          :sha, :user, :expires) RETURNING id"""),
            params,
        )
    ).scalar_one()


async def list_recent(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT id, report_code, format, rows, file_name, octet_length(content) AS size, params,
                   schedule_id, created_at, expires_at
            FROM rep.export WHERE workspace_id = :ws AND expires_at > now()
            ORDER BY created_at DESC LIMIT 100"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def get(session, workspace, export_id):
    return (
        (
            await session.execute(
                text("""
            SELECT content, content_type, file_name FROM rep.export
            WHERE id = :id AND workspace_id = :ws AND expires_at > now()"""),
                {"id": export_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def schedule_by_link(session, token_hash):
    """Runs outside a workspace transaction: app.link_lookup lets RLS match the hashed token."""
    await session.execute(text("SELECT set_config('app.link_lookup', :h, true)"), {"h": token_hash})
    return (
        (
            await session.execute(
                text("""
            SELECT id, workspace_id FROM rep.report_schedule
            WHERE link_token_hash = :h AND enabled AND deleted_at IS NULL
              AND link_expires_at > now()"""),
                {"h": token_hash},
            )
        )
        .mappings()
        .one_or_none()
    )


async def latest_for_schedule(session, workspace, schedule_id):
    return (
        (
            await session.execute(
                text("""
            SELECT id, content, content_type, file_name FROM rep.export
            WHERE workspace_id = :ws AND schedule_id = :s AND expires_at > now()
            ORDER BY created_at DESC LIMIT 1"""),
                {"ws": workspace, "s": schedule_id},
            )
        )
        .mappings()
        .one_or_none()
    )
