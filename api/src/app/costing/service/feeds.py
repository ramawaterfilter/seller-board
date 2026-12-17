"""Recurring COGS feeds (F-C07, SCR-025). A feed is fetched only on request ("Run now"),
SSRF-checked by feed_fetch, and applied through the same validation as an upload
(costs.run_import). feed_fetch functions are looked up at call time so tests can stub them."""

import asyncio

from app.costing.repo import feeds
from app.costing.service import costs, feed_fetch, records
from app.errors import AppError


async def list_feeds(db, workspace) -> list[dict]:
    async with db.transaction(workspace) as session:
        rows = await feeds.list_feeds(session, workspace)
    return [dict(r) for r in rows]


async def add(db, workspace, actor, trace_id, data: dict) -> dict:
    await asyncio.to_thread(
        feed_fetch.check_url, data["url"]
    )  # refuse private / internal hosts up front

    def make(c):
        return {
            "id": feeds.insert(
                c,
                {
                    "ws": workspace,
                    "n": data["name"],
                    "u": data["url"],
                    "a": data["active"],
                    "by": actor,
                },
            )
        }

    return await records.write(
        db,
        workspace,
        actor,
        trace_id,
        make,
        "cogs_feed.created",
        "cogs_feed",
        workspace,
        after={"name": data["name"]},
    )


async def patch(db, workspace, actor, trace_id, feed_id, revision: int, changes: dict) -> dict:
    if changes.get("url"):
        await asyncio.to_thread(feed_fetch.check_url, changes["url"])

    def run(c):
        row = feeds.update(c, workspace, feed_id, revision, changes)
        if row is None:
            raise AppError(
                409, "REVISION_CONFLICT", "The feed changed or was not found; reload and try again."
            )
        return {"id": feed_id, "revision": row}

    return await records.write(
        db,
        workspace,
        actor,
        trace_id,
        run,
        "cogs_feed.updated",
        "cogs_feed",
        feed_id,
        after=changes,
    )


async def run_now(db, workspace, actor, trace_id, feed_id) -> dict:
    """Fetch now (SSRF-checked) and apply through the same validation as an upload."""
    async with db.transaction(workspace) as session:
        feed = await feeds.get(session, workspace, feed_id)
    if feed is None:
        raise AppError(404, "NOT_FOUND", "Feed was not found.")
    if not feed["active"]:
        raise AppError(409, "FEED_PAUSED", "Resume the feed before running it.")
    status, result, problems = "ok", None, []
    try:
        content = await asyncio.to_thread(feed_fetch.fetch, feed["url"])
        result = await records.write(
            db,
            workspace,
            actor,
            trace_id,
            lambda c: costs.run_import(
                c, workspace, actor, f"feed-{feed_id}.csv", content, "commit", "feed", feed_id
            ),
            "cogs_feed.applied",
            "cogs_feed",
            feed_id,
        )
    except AppError as exc:
        status = exc.code
        # IMPORT_HAS_ERRORS row errors (first 200; row, field, code, fixed message; no cells).
        problems = (exc.details or {}).get("fields", [])
    async with db.transaction(workspace) as session:
        await feeds.record_run(
            session, workspace, feed_id, status, (result or {}).get("batches"), problems
        )
    if result is None:
        raise AppError(
            422,
            status,
            "The feed could not be applied; see its last status.",
            {"fields": problems},
        )
    return result
