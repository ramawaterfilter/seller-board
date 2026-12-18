"""Merge a duplicate product variant into the real one (owner request 2026-12-17; REQ-024,
REQ-085; CALC-087 one COGS master shared across identifiers). Read-time mapping: ledger rows
keep their variant; from `effective_from` the duplicate's lines count under the target and use
the target's COGS (cost.effective_variant). `effective_from` is the first day after the latest
closed month of the stores the duplicate sold in, so closed months never change (REQ-174).
No chains. Undo soft-deletes the row and is refused once a month on or after effective_from has
been closed for such a store. Every write is audited in the same transaction."""

from datetime import date

from app.costing.repo import common, merges, products
from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.domain.periods import first_day, next_key
from app.workspace.service.periods import closed_months, require_open

FAR_PAST = date(1970, 1, 1)  # nothing closed: the merge covers every day


def _invalid(message: str) -> AppError:
    return AppError(422, "MERGE_INVALID", message)


async def _variant(session, workspace, variant_id) -> dict:
    row = await products.variant(session, workspace, variant_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Product variant was not found.")
    return dict(row)


def _out(row) -> dict:
    return {k: (str(v) if k.endswith("_id") or k == "id" else v) for k, v in dict(row).items()}


async def merge(db, workspace, actor, trace_id, from_id, to_id) -> dict:
    async with db.transaction(workspace) as session:
        await merges.lock_workspace(session, workspace)
        source = await _variant(session, workspace, from_id)
        target = await _variant(session, workspace, to_id)
        if from_id == to_id:
            raise _invalid("A product cannot be merged into itself.")
        if await merges.live_from(session, workspace, from_id):
            raise _invalid("This product is already merged; undo that merge first.")
        if await merges.live_from(session, workspace, to_id):
            raise _invalid("The target is itself merged into another product; pick that one.")
        if await merges.is_target(session, workspace, from_id):
            raise _invalid("Other products are merged into this one; it cannot be merged.")
        stores = await merges.sold_stores(session, workspace, from_id)
        keys = await session.run_sync(
            lambda c: [k for store in stores for k in closed_months(c, workspace, store)]
        )
        since = first_day(next_key(max(keys))) if keys else FAR_PAST
        row = await merges.insert(
            session, {"ws": workspace, "src": from_id, "dst": to_id, "since": since, "by": actor}
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="product.merged",
            trace_id=trace_id,
            entity_type="variant_merge",
            entity_id=str(row["id"]),
            after={
                "from": source["variant_sku"],
                "to": target["variant_sku"],
                "effective_from": str(since),
            },
        )
    return _out(row)


async def unmerge(db, workspace, actor, trace_id, from_id, revision: int) -> None:
    async with db.transaction(workspace) as session:
        await merges.lock_workspace(session, workspace)
        row = await merges.live_from(session, workspace, from_id, lock=True)
        if row is None:
            raise AppError(404, "NOT_FOUND", "This product is not merged.")
        if row["revision"] != revision:
            raise AppError(409, "REVISION_CONFLICT", "Merge changed. Refresh before trying again.")
        stores = await merges.sold_stores(session, workspace, from_id)
        since = row["effective_from"]

        def guard(conn):
            for store in stores:
                require_open(conn, workspace, store, since, None, "Undoing the merge")

        await session.run_sync(guard)
        await common.soft_delete(session, "cost.variant_merge", workspace, row["id"])
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="product.unmerged",
            trace_id=trace_id,
            entity_type="variant_merge",
            entity_id=str(row["id"]),
            before={"effective_from": str(since), "to_variant_id": str(row["to_variant_id"])},
        )


def merged_variant_ids(conn, workspace) -> set:
    """For other contexts (reporting data quality): duplicates with a live merge."""
    return merges.merged_variant_ids(conn, workspace)
