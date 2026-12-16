"""Finance use cases (WP-25): cashflow view and manual cash entries (SCR-112, CALC-073), GL
account mapping and the journal CSV (SCR-113, CON-27 file export; nothing is posted to an
accounting system). Writes append platform.audit_log in the same transaction."""

from datetime import UTC, datetime
from decimal import Decimal

from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.service import report
from app.reporting.repo import finance as repo
from app.reporting.service import cashflow, files


def _scope(conn, workspace, user_id, f):
    stores, currency, today = report.context(
        conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
    )
    start, end = report.resolve_period(
        f.period, today, report.first_day(conn, workspace, stores), f.start, f.end
    )
    return stores, currency, today, start, end


async def cashflow_view(db, workspace, user_id, f) -> dict:
    """{currency, from, to, monthly (cashflow.monthly), entries}; money still Decimal."""

    def build(conn):
        stores, currency, today, start, end = _scope(conn, workspace, user_id, f)
        res = cashflow.monthly(conn, workspace, stores, currency, start, end, today)
        entries = repo.recent_entries(conn, workspace)
        return {"currency": currency, "from": start, "to": end, "monthly": res, "entries": entries}

    async with db.transaction(workspace) as session:
        return await session.run_sync(build)


async def add_entry(db, workspace, user_id, trace_id, body):
    """body: CashEntry."""
    async with db.transaction(workspace) as session:
        row = await repo.insert_entry(
            session,
            {
                "ws": workspace,
                "day": body.day,
                "kind": body.kind,
                "amount": Decimal(body.amount),
                "cur": body.currency,
                "note": body.note,
                "user": user_id,
            },
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="finance.cash_entry_added",
            trace_id=trace_id,
            entity_type="cash_entry",
            entity_id=str(row["id"]),
            after=body.model_dump(mode="json"),
        )
    return row


async def delete_entry(db, workspace, user_id, trace_id, entry_id, revision: int) -> None:
    async with db.transaction(workspace) as session:
        n = await repo.soft_delete_entry(session, workspace, entry_id, revision)
        if not n:
            raise AppError(
                409, "REVISION_CONFLICT", "Entry changed or is gone. Refresh before trying again."
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="finance.cash_entry_deleted",
            trace_id=trace_id,
            entity_type="cash_entry",
            entity_id=str(entry_id),
        )


async def accounts(db, workspace) -> list[dict]:
    async with db.transaction(workspace) as session:
        rows = await repo.account_map(session, workspace)
    return [
        {"pnl_line": k, "default": v, "account": rows.get(k, v)}
        for k, v in cashflow.DEFAULT_ACCOUNTS.items()
    ]


async def map_accounts(db, workspace, user_id, trace_id, mapping: dict) -> None:
    unknown = set(mapping) - set(cashflow.DEFAULT_ACCOUNTS)
    if unknown or any(not 1 <= len(v.strip()) <= 120 for v in mapping.values()):
        raise AppError(400, "VALIDATION_ERROR", "Unknown P&L line or empty account name.")
    async with db.transaction(workspace) as session:
        for line, account in mapping.items():
            await repo.upsert_account(session, workspace, line, account.strip(), user_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="finance.accounts_mapped",
            trace_id=trace_id,
            entity_type="gl_account_map",
            entity_id=str(workspace),
            after=mapping,
        )


async def journal_csv(db, workspace, user_id, f) -> tuple[bytes, str]:
    """Journal CSV per month and store -> (content, file name). QuickBooks and Tally import
    formats are open (DISC-23); only this documented generic layout is produced."""

    def build(conn):
        stores, currency, _, start, end = _scope(conn, workspace, user_id, f)
        mapped = repo.account_map_sync(conn, workspace)
        lines = cashflow.journal(conn, workspace, stores, currency, start, end, mapped)
        table = files.Table(
            "journal",
            "Journal export",
            "Monthly journal per store against a channel clearing account.",
            currency,
            [
                files.Column("month", "text", "Month"),
                files.Column("store", "text", "Store"),
                files.Column("account", "text", "GL account"),
                files.Column("debit", "money", "Debit"),
                files.Column("credit", "money", "Credit"),
                files.Column("currency", "text", "Currency"),
                files.Column("memo", "text", "Memo"),
            ],
            [
                [x["month"], x["store"], x["account"], x["debit"], x["credit"], currency, x["memo"]]
                for x in lines
            ],
        )
        return files.render(table, "csv", datetime.now(UTC))[0], f"journal-{start}-{end}.csv"

    async with db.transaction(workspace) as session:
        return await session.run_sync(build)
