"""Stock feeds (WP-15): a published CSV (e.g. a Google Sheet) -> dated stock snapshots per
warehouse x variant. All-or-nothing per run: one bad row and nothing is written. Each warehouse
counts stock from one source only (Shopify or feed; see repo.stock.FEED_OWNED)."""

import asyncio
import logging
from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app.errors import AppError
from app.inventory.domain.stock_feed import parse, problem
from app.inventory.repo import stock as repo
from app.platform import feed_fetch
from app.platform.audit import append_audit

log = logging.getLogger("rci.stock_feeds")
feed_owned = repo.feed_owned
upsert_shopify_snapshot = repo.upsert_shopify_snapshot  # ingestion's Shopify normaliser
shopify_snapshot_keys = repo.shopify_snapshot_keys


def apply(conn, workspace: UUID, content: str, now: datetime, commit: bool) -> dict:
    today = now.astimezone(ZoneInfo(repo.store_timezone(conn, workspace))).date()
    rows, problems = parse(content, today)
    bad_rows = {p["row"] for p in problems}
    variants = repo.variants_by_sku(conn, workspace, sorted({r["sku"] for r in rows}))
    places = repo.feed_locations(conn, workspace)
    owned = repo.feed_owned(conn, workspace)
    totals: dict = defaultdict(int)
    skipped = {"not_stock": 0, "shopify_counts": 0}
    for r in rows:
        found = variants.get(r["sku"], set())
        before = len(problems)
        if not found:
            problems.append(problem(r["row"], "sku", "No product with this SKU."))
        elif len(found) > 1:
            problems.append(problem(r["row"], "sku", "This SKU matches more than one product."))
        if r["location"] not in places:
            problems.append(
                problem(r["row"], "location", "Location is not mapped to a warehouse yet.")
            )
        if len(problems) > before:
            bad_rows.add(r["row"])
            continue
        warehouse = places[r["location"]]
        if warehouse is None:
            skipped["not_stock"] += 1
        elif warehouse not in owned:
            skipped["shopify_counts"] += 1  # the warehouse is pinned to Shopify
        else:
            totals[(warehouse, next(iter(found)), r["day"])] += r["qty"]
    problems.sort(key=lambda p: p["row"])
    write = commit and not problems
    if write:
        for (warehouse, variant, day), qty in totals.items():
            repo.write_snapshot(conn, workspace, warehouse, variant, day, qty)
    return {
        "status": "INVALID_ROWS" if problems else "ok",
        "rows": len({r["row"] for r in rows} | bad_rows),
        "valid_rows": len({r["row"] for r in rows} - bad_rows),
        "snapshots": len(totals) if write else 0,
        "skipped": skipped,
        "problems": problems,
        "locations": sorted({r["location"] for r in rows}),
    }


async def run_feed(
    database, workspace: UUID, feed: dict, user: UUID | None, trigger: str, trace: str
) -> dict:
    """Fetch (SSRF-checked) then validate or apply, record the run and audit it."""
    content, failed = None, None
    try:
        content = await asyncio.to_thread(feed_fetch.fetch, feed["url"])
    except AppError as exc:
        failed = exc
    now = datetime.now(UTC)
    async with database.transaction(workspace) as session:
        if failed is not None:
            result = {
                "status": failed.code,
                "rows": None,
                "valid_rows": 0,
                "snapshots": 0,
                "skipped": {},
                "problems": [problem(0, "url", failed.message)],
                "locations": [],
            }
        else:
            result = await session.run_sync(
                lambda c: apply(c, workspace, content, now, trigger != "validate")
            )
        run = {k: result[k] for k in ("status", "rows", "snapshots", "problems", "locations")}
        await session.run_sync(
            lambda c: repo.record_run(
                c, workspace, feed["id"], {**run, "trigger": trigger, "trace": trace, "u": user}
            )
        )
        if trigger != "validate":
            await append_audit(
                session,
                workspace_id=workspace,
                actor_user_id=user if trigger == "manual" else None,
                action="stock_feed.applied" if result["status"] == "ok" else "stock_feed.failed",
                trace_id=trace,
                entity_type="stock_feed",
                entity_id=str(feed["id"]),
                after={k: result[k] for k in ("status", "rows", "snapshots", "skipped")}
                | {"trigger": trigger},
            )
    return result


async def run_due(database, limit: int = 20) -> int:
    """Worker hook: run due feeds one at a time (claim is atomic across workers)."""
    done = 0
    while done < limit:
        async with database.sessions.begin() as session:
            due = await session.run_sync(repo.claim_due_feed)
        if due is None:
            break
        result = await run_feed(
            database, due["workspace_id"], due, due["created_by"], "schedule", uuid4().hex
        )
        log.info("stock feed=%s status=%s rows=%s", due["id"], result["status"], result["rows"])
        done += 1
    return done


# --- warehouses, locations and feed settings (sync; called through session.run_sync) ----------
def _check_revision(row: dict | None, revision: int | None, what: str) -> None:
    if row is None and revision is None:
        return
    if row is None:
        raise AppError(404, "NOT_FOUND", f"{what} was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", f"{what} changed. Refresh before trying again.")


def warehouses(conn, workspace: UUID) -> list[dict]:
    rows = repo.warehouses(conn, workspace)
    owned = repo.feed_owned(conn, workspace)
    for w in rows:
        w["counts_from"] = "feed" if w["id"] in owned else "shopify"
    return rows


def create_warehouse(conn, workspace: UUID, data: dict) -> dict:
    if repo.code_taken(conn, workspace, data["code"]):
        raise AppError(409, "WAREHOUSE_CODE_TAKEN", "A warehouse with this code exists.")
    return repo.insert_warehouse(conn, workspace, data)


def update_warehouse(conn, workspace: UUID, warehouse_id: UUID, revision: int, changes: dict):
    before = repo.warehouse(conn, workspace, warehouse_id, lock=True)
    if before is None:
        raise AppError(404, "NOT_FOUND", "Warehouse was not found.")
    _check_revision(before, revision, "Warehouse")
    return before, repo.update_warehouse(conn, workspace, warehouse_id, changes)


def locations(conn, workspace: UUID) -> list[dict]:
    return repo.seen_locations(conn, workspace)


def map_location(conn, workspace: UUID, source: str, name: str, warehouse_id, revision):
    if warehouse_id is not None and repo.warehouse(conn, workspace, warehouse_id) is None:
        raise AppError(422, "WAREHOUSE_UNKNOWN", "Choose a warehouse of this workspace.")
    before = repo.location(conn, workspace, source, name)
    if before is None and revision is not None:
        raise AppError(409, "REVISION_CONFLICT", "Mapping changed. Refresh before trying again.")
    _check_revision(before, revision, "Mapping")
    return before, repo.save_location(conn, workspace, source, name, warehouse_id)


def feeds(conn, workspace: UUID) -> list[dict]:
    runs = repo.last_runs(conn, workspace)
    return [{**f, "last_run": runs.get(f["id"])} for f in repo.feeds(conn, workspace)]


def feed(conn, workspace: UUID, feed_id: UUID) -> dict:
    row = repo.feed(conn, workspace, feed_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Feed was not found.")
    return row


def create_feed(conn, workspace: UUID, user: UUID, data: dict) -> dict:
    feed_fetch.check_url(data["url"])
    return repo.insert_feed(conn, workspace, user, data)


def update_feed(conn, workspace: UUID, feed_id: UUID, revision: int, changes: dict) -> dict:
    if "url" in changes:
        feed_fetch.check_url(changes["url"])
    before = repo.feed(conn, workspace, feed_id, lock=True)
    if before is None:
        raise AppError(404, "NOT_FOUND", "Feed was not found.")
    _check_revision(before, revision, "Feed")
    return repo.update_feed(conn, workspace, feed_id, changes)
