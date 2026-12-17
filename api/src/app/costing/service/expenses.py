"""Indirect and variable expenses (WP-10, SCR-030 / SCR-031; F-D07, F-D08). Validation mirrors
the cost.expense CHECKs with readable 422s; writes are revisioned, soft-deleted and audited."""

from decimal import Decimal

from app.costing.domain.rules import expense_changes_closed
from app.costing.repo import expenses
from app.costing.service import records
from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.domain.periods import first_day
from app.workspace.service.periods import closed_months, require_open

FREQUENCIES = ("one_time", "daily", "weekly", "monthly", "monthly_amortized")
BASES = ("pct_of_sales", "per_order", "per_unit", "pct_ad_spend")


def check_expense(e: dict) -> None:
    """Mirror of the cost.expense CHECKs with readable 422s."""

    def bad(message):
        raise AppError(400, "VALIDATION_ERROR", message)

    if e["kind"] not in ("indirect", "variable"):
        bad("Kind must be indirect or variable.")
    if (e.get("amount") is None) != (e.get("currency") is None):
        bad("Amount and currency go together.")
    if e.get("ends_on") and e["ends_on"] < e["starts_on"]:
        bad("End date is before the start date.")
    if e["kind"] == "indirect":
        if e.get("frequency") not in FREQUENCIES or e.get("amount") is None:
            bad("Indirect expenses need an amount, currency and frequency.")
        if e.get("calc_basis") or e.get("rate") is not None or e.get("show_under_advertising"):
            bad("Indirect expenses have no basis, rate or advertising flag.")
    else:
        basis = e.get("calc_basis")
        if basis not in BASES or e.get("frequency"):
            bad("Variable expenses need a basis and no frequency.")
        if basis in ("pct_of_sales", "pct_ad_spend") and (
            e.get("rate") is None or e.get("amount") is not None
        ):
            bad("Percentage bases need a rate (fraction 0..1) and no amount.")
        if basis in ("per_order", "per_unit") and (
            e.get("amount") is None or e.get("rate") is not None
        ):
            bad("Per-order and per-unit bases need an amount and currency, no rate.")


async def _guard_closed(session, workspace, old: dict | None, new: dict | None) -> None:
    """REQ-174: an expense write must not change a closed month's lines (422 PERIOD_CLOSED, month
    and store in details). A store's expense checks that store's closed months; a
    workspace-wide one (allocated across stores, CALC-023) checks every store's."""
    stores = {e.get("store_id") for e in (old, new) if e is not None}
    scope = None if None in stores else next(iter(stores)) if len(stores) == 1 else None

    def run(conn):
        month = expense_changes_closed(old, new, closed_months(conn, workspace, scope))
        if month:
            day = first_day(month)
            require_open(conn, workspace, scope, day, day, "This expense change")

    await session.run_sync(run)


def _values(e: dict) -> dict:
    return {
        **e,
        "amount": None if e.get("amount") is None else Decimal(e["amount"]),
        "rate": None if e.get("rate") is None else Decimal(e["rate"]),
    }


async def list_expenses(db, workspace, kind):
    async with db.transaction(workspace) as session:
        return await expenses.list_expenses(session, workspace, kind)


async def create(db, workspace, actor, trace_id, data: dict):
    check_expense(data)
    async with db.transaction(workspace) as session:
        await records.owned(session, workspace, "ws.store", data["store_id"], "store")
        await _guard_closed(session, workspace, None, data)
        row = await expenses.insert(session, {**_values(data), "ws": workspace, "user": actor})
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="expense.created",
            trace_id=trace_id,
            entity_type="expense",
            entity_id=str(row["id"]),
            after={
                k: None if data[k] is None else str(data[k]) for k in ("kind", *expenses.FIELDS)
            },
        )
    return row


async def _locked_expense(session, workspace, expense_id, revision) -> dict:
    row = await expenses.lock(session, workspace, expense_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Expense was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Expense changed. Refresh before trying again.")
    return dict(row)


async def update(db, workspace, actor, trace_id, expense_id, patch: dict):
    revision, changes = records.split_patch(patch)
    async with db.transaction(workspace) as session:
        row = await _locked_expense(session, workspace, expense_id, revision)
        merged = {**row, **changes}
        merged["amount"] = None if merged.get("amount") is None else str(merged["amount"])
        merged["rate"] = None if merged.get("rate") is None else str(merged["rate"])
        check_expense(merged)
        await records.owned(session, workspace, "ws.store", changes.get("store_id"), "store")
        # only the patched keys (_values adds amount / rate, which must not be nulled here)
        values = {k: v for k, v in _values(merged).items() if k in changes}
        await _guard_closed(session, workspace, row, merged)
        updated = await expenses.update(session, workspace, expense_id, values)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="expense.updated",
            trace_id=trace_id,
            entity_type="expense",
            entity_id=str(expense_id),
            before={k: None if row[k] is None else str(row[k]) for k in changes},
            after={k: None if v is None else str(v) for k, v in changes.items()},
        )
    return updated


async def delete(db, workspace, actor, trace_id, expense_id, revision: int) -> None:
    async with db.transaction(workspace) as session:
        row = await _locked_expense(session, workspace, expense_id, revision)
        await _guard_closed(session, workspace, row, None)
        await expenses.soft_delete(session, workspace, expense_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="expense.deleted",
            trace_id=trace_id,
            entity_type="expense",
            entity_id=str(expense_id),
            before={"name": row["name"], "kind": row["kind"]},
        )
