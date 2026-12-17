# ruff: noqa: E501
"""cost.cogs_feed rows (SCR-025, F-C07)."""

import json

from sqlalchemy import text


async def list_feeds(session, workspace):
    return (
        (
            await session.execute(
                text("""SELECT id, name, url, active, last_run_at, last_status, last_rows, last_errors, revision
                                              FROM cost.cogs_feed WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY name"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


def insert(conn, params: dict):
    """params: ws, n, u, a, by."""
    return conn.execute(
        text("""INSERT INTO cost.cogs_feed (workspace_id, name, url, active, created_by)
                                        VALUES (:ws, :n, :u, :a, :by) RETURNING id"""),
        params,
    ).scalar_one()


def update(conn, workspace, feed_id, revision: int, changes: dict):
    sets = ", ".join(f"{k} = :{k}" for k in changes) or "name = name"
    return conn.execute(
        text(f"""UPDATE cost.cogs_feed SET {sets}, revision = revision + 1 WHERE id = :id AND workspace_id = :ws
                                 AND revision = :rev AND deleted_at IS NULL RETURNING revision"""),
        {"id": feed_id, "ws": workspace, "rev": revision, **changes},
    ).scalar_one_or_none()


async def get(session, workspace, feed_id):
    return (
        (
            await session.execute(
                text(
                    "SELECT id, url, active FROM cost.cogs_feed WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL"
                ),
                {"id": feed_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def record_run(session, workspace, feed_id, status: str, rows, errors: list) -> None:
    await session.execute(
        text("""UPDATE cost.cogs_feed SET last_run_at = now(), last_status = :s, last_rows = :r,
                                      last_errors = CAST(:e AS jsonb) WHERE id = :id AND workspace_id = :ws"""),
        {"s": status, "r": rows, "e": json.dumps(errors[:200]), "id": feed_id, "ws": workspace},
    )
