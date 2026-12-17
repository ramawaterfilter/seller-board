"""Fee-code classification (WP-07, SCR-032): every ledger fee code maps to one P&L line;
unknown codes stay `unclassified` (and in totals) until a person classifies them."""

from app.costing.repo import fees, stores
from app.errors import AppError
from app.ledger.service import records as ledger_records
from app.platform.audit import append_audit

PNL_LINES = (
    "payment_fee",
    "marketplace_fee",
    "shipping",
    "refund_admin",
    "tax_withheld",
    "other",
    "unclassified",
)


async def taxonomy(db, workspace):
    """-> (workspace timezone, taxonomy rows with per-currency event totals)."""
    async with db.transaction(workspace) as session:
        timezone = await stores.workspace_timezone(session, workspace)
        rows = await fees.taxonomy_with_totals(session, workspace)
    return timezone, rows


async def classify(db, workspace, actor, trace_id, taxonomy_id, revision: int, pnl_line: str):
    if pnl_line not in PNL_LINES:
        raise AppError(400, "VALIDATION_ERROR", "Unknown P&L line.")
    async with db.transaction(workspace) as session:
        row = await fees.lock(session, workspace, taxonomy_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Fee code was not found.")
        if row["revision"] != revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Fee code changed. Refresh before trying again."
            )
        updated = await ledger_records.classify_fee(
            session, workspace, taxonomy_id, pnl_line, actor
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="fee_taxonomy.classified",
            trace_id=trace_id,
            entity_type="fee_taxonomy",
            entity_id=str(taxonomy_id),
            before={"pnl_line": row["pnl_line"]},
            after={"pnl_line": pnl_line},
        )
    return dict(updated)
