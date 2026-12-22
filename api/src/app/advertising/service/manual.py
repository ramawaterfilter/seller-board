"""Manual ad spend (WP-37, REQ-117; owner request 2026-12-17; CALC-079 / 030 / 031 / 059).
Spend only (marketing omitted v0.3): manual accounts (one store each), a monthly total spread
evenly over the month's days, and a daily CSV import (validate_only -> commit). Every day is
written as `csv_upload` (ESTIMATE) through the raw-first ledger writer; an `api` row of the same
account x day always wins (rule 15). Closed months of the store are refused (REQ-174). Every
write is audited in its transaction."""

import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from app.advertising.domain.spend import Q4, ZERO, plan, spread_month
from app.advertising.repo import manual as repo
from app.errors import AppError
from app.ingestion.service.connections import manual_ads_connector
from app.ledger.domain.facts import SpendDay
from app.ledger.service.writer import StoreRef, ingest
from app.platform.audit import append_audit
from app.workspace.domain.periods import KEY, first_day, last_day, month_key
from app.workspace.service.periods import closed_months, require_open

PLATFORMS = ("google_ads", "meta_ads", "amazon_ads", "tiktok_ads", "csv_other")
COLUMNS = ("date", "account", "amount", "currency")
MAX_BYTES, MAX_ROWS, MAX_ERRORS = 1_000_000, 5_000, 200


def money(amount, currency) -> dict:
    return {"amount": format(Decimal(amount).quantize(Q4), "f"), "currency": currency}


def _account_out(a: dict) -> dict:
    keys = ("id", "name", "platform", "store_id", "store_name", "currency", "status", "revision")
    return {k: str(a[k]) if k in ("id", "store_id") else a[k] for k in keys}


def _write(conn, workspace, account: dict, days: dict[date, Decimal]) -> None:
    """Raw-first ledger write of the account's days (cause manual_edit; later ones restate)."""
    if not days:
        return
    ref = StoreRef(
        account["store_id"],
        workspace,
        account["channel"],
        account["legal_entity_id"],
        account["connector_id"],
    )
    facts = [
        SpendDay(
            account["platform"],
            account["external_account_id"],
            day,
            spend,
            account["currency"],
            "csv_upload",
        )
        for day, spend in sorted(days.items())
    ]
    ingest(conn, ref, facts, cause="manual_edit", nonce=uuid4().hex)


async def _audited(db, workspace, actor, trace_id, action, fn, entity_type="ad_account"):
    """Run fn(conn) -> (entity id, before, after, result) and audit it in one transaction."""
    async with db.transaction(workspace) as session:
        entity, before, after, out = await session.run_sync(fn)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action=action,
            trace_id=trace_id,
            entity_type=entity_type,
            entity_id=str(entity),
            before=before,
            after=after,
        )
    return out


def _locked(conn, workspace, account_id) -> dict:
    account = repo.account(conn, workspace, account_id)
    if account is None:
        raise AppError(404, "NOT_FOUND", "Ad account was not found.")
    return account


def _month(key: str) -> tuple[date, date]:
    if not KEY.fullmatch(key or ""):
        raise AppError(400, "VALIDATION_ERROR", "Month must look like 2026-11.")
    return first_day(key), last_day(key)


# ---- accounts -----------------------------------------------------------------------------
def ensure_upload_account(conn, params: dict) -> None:
    """Idempotent settlement-fed upload account of a store (marketplace uploads, CALC-079)."""
    repo.insert_settlement_account(conn, params)


async def list_accounts(db, workspace) -> dict:
    async with db.transaction(workspace) as session:
        rows = await session.run_sync(lambda c: repo.accounts(c, workspace))
    return {"items": [_account_out(a) for a in rows], "platforms": list(PLATFORMS)}


async def create_account(db, workspace, actor, trace_id, data: dict) -> dict:
    name = data["name"].strip()
    if not name:
        raise AppError(400, "VALIDATION_ERROR", "Name the ad account.")

    def run(conn):
        store = repo.store(conn, workspace, data["store_id"])
        if store is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        if store["legal_entity_id"] is None:
            raise AppError(422, "STORE_ENTITY_MISSING", "Give the store a legal entity first.")
        account_id = repo.insert_account(
            conn,
            {
                "ws": workspace,
                "connector": manual_ads_connector(conn, workspace),
                "platform": data["platform"],
                "ext": f"MANUAL-{uuid4().hex[:12].upper()}",  # stable synthetic key
                "entity": store["legal_entity_id"],
                "currency": data.get("currency") or store["currency"],
                "tz": store["timezone"],
                "name": name,
                "store": store["id"],
            },
        )
        if account_id is None:
            raise AppError(409, "AD_ACCOUNT_EXISTS", "An ad account with this name exists.")
        out = _account_out(repo.account(conn, workspace, account_id, lock=False))
        return account_id, None, out, out

    return await _audited(db, workspace, actor, trace_id, "ad_account.created", run)


async def set_status(db, workspace, actor, trace_id, account_id, status, revision) -> dict:
    def run(conn):
        account = _locked(conn, workspace, account_id)
        if account["revision"] != revision:
            raise AppError(409, "REVISION_CONFLICT", "Ad account changed. Refresh first.")
        repo.set_status(conn, workspace, account_id, status)
        out = _account_out(repo.account(conn, workspace, account_id, lock=False))
        return account_id, {"status": account["status"]}, {"status": status}, out

    return await _audited(db, workspace, actor, trace_id, "ad_account.status_changed", run)


# ---- monthly totals ------------------------------------------------------------------------
async def list_months(db, workspace) -> dict:
    async with db.transaction(workspace) as session:
        rows = await session.run_sync(lambda c: repo.months(c, workspace))
    return {
        "items": [
            {
                "account_id": str(r["account_id"]),
                "account_name": r["account_name"],
                "store_id": str(r["store_id"]),
                "month": r["month"],
                "total": money(r["total"], r["currency"]),
                "days": r["days"],
                "source": "api" if r["api"] and not r["estimate"] else "estimate",
                "estimate": r["estimate"],
                "api_days": r["api"],
            }
            for r in rows
        ]
    }


async def put_month(db, workspace, actor, trace_id, account_id, key: str, amount: str) -> dict:
    """Spread `amount` over the month's days; re-entry replaces the month's manual days."""
    first, last = _month(key)
    total = Decimal(amount)

    def run(conn):
        account = _locked(conn, workspace, account_id)
        if account["status"] != "active":
            raise AppError(422, "AD_ACCOUNT_PAUSED", "Resume the ad account to enter spend.")
        require_open(conn, workspace, account["store_id"], first, last, "This ad spend")
        current = repo.days(conn, workspace, account, first, last)
        writes, unchanged, superseded = plan(current, spread_month(key, total))
        _write(conn, workspace, account, writes)
        out = {
            "account_id": str(account_id),
            "month": key,
            "total": money(total, account["currency"]),
            "written_days": len(writes),
            "unchanged_days": unchanged,
            "superseded_days": superseded,  # API spend on these days wins (rule 15)
        }
        return account_id, None, out, out

    return await _audited(db, workspace, actor, trace_id, "ad_spend.month_entered", run)


async def delete_month(db, workspace, actor, trace_id, account_id, key: str) -> dict:
    """Clear the month's manual (csv_upload) days to zero through the writer, so the ledger
    replays the deletion; `api` rows are never touched."""
    first, last = _month(key)

    def run(conn):
        account = _locked(conn, workspace, account_id)
        require_open(conn, workspace, account["store_id"], first, last, "Deleting this ad spend")
        current = repo.days(conn, workspace, account, first, last)
        manual = {d: ZERO for d, (source, _) in current.items() if source == "csv_upload"}
        writes, _, _ = plan(current, manual)
        _write(conn, workspace, account, writes)
        out = {"account_id": str(account_id), "month": key, "cleared_days": len(writes)}
        return account_id, None, out, out

    return await _audited(db, workspace, actor, trace_id, "ad_spend.month_deleted", run)


# ---- daily CSV import ----------------------------------------------------------------------
def _parse(conn, workspace, content: str, lock: bool):
    """(rows read, good rows {account id: {day: spend}}, accounts by id, row errors)."""
    if len(content.encode()) > MAX_BYTES:
        raise AppError(422, "IMPORT_TOO_LARGE", "Files up to 1 MB are accepted.")
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if set(COLUMNS) - {(h or "").strip().lower() for h in reader.fieldnames or ()}:
        raise AppError(422, "IMPORT_COLUMNS", "Columns must be date, account, amount, currency.")
    accounts = repo.accounts(conn, workspace, lock=lock)
    by_key = {str(a["id"]): a for a in accounts} | {a["name"].lower(): a for a in accounts}
    closed = {a["id"]: set(closed_months(conn, workspace, a["store_id"])) for a in accounts}
    errors, good, first_row, read = [], {}, {}, 0
    for n, raw in enumerate(reader, start=2):
        read += 1
        if read > MAX_ROWS:
            raise AppError(422, "IMPORT_TOO_LARGE", "At most 5,000 rows per file.")
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}

        def bad(field, code, msg, n=n):
            errors.append({"row": n, "field": field, "code": code, "message": msg})

        if any(row.get(c, "")[:1] in ("=", "+", "@") for c in COLUMNS):
            bad("*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
            continue
        account = by_key.get(row["account"].lower())
        if account is None:
            bad("account", "UNKNOWN_ACCOUNT", "No manual ad account with this name or id.")
        elif account["status"] != "active":
            bad("account", "AD_ACCOUNT_PAUSED", "This ad account is paused.")
            account = None
        try:
            day = date.fromisoformat(row["date"])
        except ValueError:
            day = None
            bad("date", "INVALID_DATE", "Use YYYY-MM-DD.")
        try:
            spend = Decimal(row["amount"])
            if not spend.is_finite() or spend < 0 or spend.as_tuple().exponent < -4:
                raise InvalidOperation
        except InvalidOperation:
            spend = None
            bad("amount", "INVALID_AMOUNT", "Spend must be a non-negative amount, 4 decimals max.")
        if account and row["currency"] != account["currency"]:
            bad("currency", "CURRENCY_MISMATCH", f"This account spends in {account['currency']}.")
            continue
        if account is None or day is None or spend is None:
            continue
        if month_key(day) in closed[account["id"]]:
            bad("date", "PERIOD_CLOSED", f"{month_key(day)} is closed for this account's store.")
            continue
        key = (account["id"], day)
        if key in first_row:
            bad("date", "DUPLICATE_ROW", f"Row {first_row[key]} already sets this account and day.")
            continue
        first_row[key] = n
        good.setdefault(account["id"], {})[day] = spend
    errors.sort(key=lambda e: e["row"])
    return read, good, {a["id"]: a for a in accounts}, errors


def run_import(conn, workspace, content: str, mode: str) -> dict:
    commit = mode == "commit"
    read, good, accounts, errors = _parse(conn, workspace, content, lock=commit)
    result = {
        "rows": read,
        "valid_rows": sum(len(d) for d in good.values()),
        "errors": errors[:MAX_ERRORS],
    }
    if not commit:
        return result
    if errors:
        raise AppError(
            422,
            "IMPORT_HAS_ERRORS",
            "Fix the listed rows, then validate again.",
            {"fields": result["errors"]},
        )
    written = unchanged = superseded = 0
    for account_id, wanted in good.items():
        account = accounts[account_id]
        current = repo.days(conn, workspace, account, min(wanted), max(wanted))
        writes, same, api = plan(current, wanted)
        _write(conn, workspace, account, writes)
        written, unchanged, superseded = written + len(writes), unchanged + same, superseded + api
    # Idempotent: committing the same file again finds every day unchanged and writes nothing.
    return result | {
        "written_days": written,
        "unchanged_days": unchanged,
        "superseded_days": superseded,
    }


async def import_file(db, workspace, actor, trace_id, file_name, content, mode) -> dict:
    if mode == "validate_only":  # writes nothing, not even audit
        async with db.transaction(workspace) as session:
            return await session.run_sync(lambda c: run_import(c, workspace, content, mode))

    def run(conn):
        out = run_import(conn, workspace, content, mode)
        return workspace, None, {"file": file_name[:200], **_counts(out)}, out

    return await _audited(db, workspace, actor, trace_id, "ad_spend.imported", run, "workspace")


def _counts(out: dict) -> dict:
    keys = ("rows", "written_days", "unchanged_days", "superseded_days")
    return {k: out[k] for k in keys}
