"""Reporting API (WP-11 / WP-25; SCR-110..113). Reads need profit.read; saving exports,
schedules, cash entries and account mapping are writes (CSRF, demo read-only, audit).
Exports are built synchronously and kept 30 days (a worker takes over in M9). Signed links
serve the latest export of an enabled schedule to whoever holds the token until it expires;
tokens are stored hashed and shown once. E-mail destinations are stored but not sent until
a sender is configured. Nothing is posted to an accounting system (CON-27 file export)."""

import hashlib
import json
import secrets
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.api.routes import Filters  # shared report filter parameters
from app.profit.service import report
from app.reporting.service import cashflow, catalogue, files
from app.workspace.api.deps import database, require_permission, selected_workspace

router = APIRouter(tags=["reporting"])
READ = require_permission("profit.read", product="*", market="*")
SCHEDULE = require_permission("reports.schedule", product="*", market="*")
FINANCE = require_permission("costing.write", product="*", market="*")
Format = Literal["csv", "xlsx", "json", "bundle"]
KEEP_DAYS = 30
LINK_DAYS = 30
Q4 = Decimal("0.0001")


def money(v, currency):
    return (
        None
        if v is None
        else {"amount": format(Decimal(v).quantize(Q4), "f"), "currency": currency}
    )


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = "mtd"
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    entity: str = "consolidated"
    channel: str = ""
    store: str = ""
    currency: str = ""

    def filters(self) -> Filters:
        return Filters(
            self.entity, self.channel, self.store, self.period, self.from_, self.to, self.currency
        )


def _render(conn, workspace, user_id, code: str, f: Filters, fmt: str):
    if code not in catalogue.REPORTS:
        raise AppError(404, "NOT_FOUND", "Unknown report.")
    table = catalogue.build(conn, workspace, user_id, code, f)
    now = datetime.now(UTC)
    content, ctype, ext = files.render(table, fmt, now)
    name = f"{code}-{table.params['from']}-{table.params['to']}.{ext}"
    return table, content, ctype, name


async def _store(
    session, workspace, user_id, code, params, fmt, table, content, ctype, name, schedule=None
):
    return (
        await session.execute(
            text("""
        INSERT INTO rep.export (workspace_id, report_code, params, format, schedule_id, rows,
          file_name,
          content_type, content, sha256, created_by, expires_at)
        VALUES (:ws, :code, CAST(:params AS jsonb), :fmt, :schedule, :rows, :name, :ctype, :content,
          :sha, :user, :expires) RETURNING id"""),
            {
                "ws": workspace,
                "code": code,
                "params": json.dumps(params, default=str),
                "fmt": fmt,
                "schedule": schedule,
                "rows": len(table.rows),
                "name": name,
                "ctype": ctype,
                "content": content,
                "sha": hashlib.sha256(content).hexdigest(),
                "user": user_id,
                "expires": datetime.now(UTC) + timedelta(days=KEEP_DAYS),
            },
        )
    ).scalar_one()


def _download(content: bytes, ctype: str, name: str) -> Response:
    return Response(
        content,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/reports")
async def report_catalogue(user=Depends(READ)):
    return {
        "items": [{"code": k, "title": v[0]} for k, v in catalogue.REPORTS.items()],
        "formats": ["csv", "xlsx", "json", "bundle"],
    }


@router.get("/reports/{code}/export")
async def stream_export(
    code: str,
    request: Request,
    f: Annotated[Filters, Depends()],
    format: Format = "csv",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Download without keeping a copy (works in read-only demo workspaces too)."""
    async with database(request).transaction(workspace) as session:
        _, content, ctype, name = await session.run_sync(
            lambda conn: _render(conn, workspace, user["id"], code, f, format)
        )
    return _download(content, ctype, name)


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Format = "csv"
    params: Params = Field(default_factory=Params)


@router.post("/reports/{code}/run", status_code=201)
async def run_report(
    code: str,
    body: RunBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    """Build and keep an export for 30 days (run history)."""
    f = body.params.filters()
    async with database(request).transaction(workspace) as session:
        table, content, ctype, name = await session.run_sync(
            lambda conn: _render(conn, workspace, user["id"], code, f, body.format)
        )
        export_id = await _store(
            session,
            workspace,
            user["id"],
            code,
            table.params,
            body.format,
            table,
            content,
            ctype,
            name,
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="reports.exported",
            trace_id=request.state.trace_id,
            entity_type="export",
            entity_id=str(export_id),
            after={"report": code, "format": body.format, "rows": len(table.rows)},
        )
    return {
        "export_id": export_id,
        "file_name": name,
        "rows": len(table.rows),
        "format": body.format,
    }


@router.get("/exports")
async def export_history(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = (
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
    return {"items": [dict(r) for r in rows]}


@router.get("/exports/{export_id}")
async def get_export(
    export_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        row = (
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
    if row is None:
        raise AppError(404, "NOT_FOUND", "Export was not found or has expired.")
    return _download(bytes(row["content"]), row["content_type"], row["file_name"])


@router.get("/exports/shared/{token}")
async def shared_export(token: str, request: Request):
    """Signed private link: no session; the token is the credential (hash compared, expiry
    enforced, schedule must be enabled). Serves that schedule's latest export only."""
    if len(token) < 32 or len(token) > 128:
        raise AppError(404, "NOT_FOUND", "Link was not found or has expired.")
    db = database(request)
    async with db.sessions.begin() as session:
        await session.execute(
            text("SELECT set_config('app.link_lookup', :h, true)"), {"h": _hash(token)}
        )
        sched = (
            (
                await session.execute(
                    text("""
            SELECT id, workspace_id FROM rep.report_schedule
            WHERE link_token_hash = :h AND enabled AND deleted_at IS NULL
              AND link_expires_at > now()"""),
                    {"h": _hash(token)},
                )
            )
            .mappings()
            .one_or_none()
        )
    if sched is None:
        raise AppError(404, "NOT_FOUND", "Link was not found or has expired.")
    async with db.transaction(sched["workspace_id"]) as session:
        row = (
            (
                await session.execute(
                    text("""
            SELECT id, content, content_type, file_name FROM rep.export
            WHERE workspace_id = :ws AND schedule_id = :s AND expires_at > now()
            ORDER BY created_at DESC LIMIT 1"""),
                    {"ws": sched["workspace_id"], "s": sched["id"]},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AppError(404, "NOT_FOUND", "No export has been produced for this link yet.")
        await append_audit(
            session,
            workspace_id=sched["workspace_id"],
            actor_user_id=None,
            action="reports.link_downloaded",
            trace_id=request.state.trace_id,
            entity_type="export",
            entity_id=str(row["id"]),
        )
    return _download(bytes(row["content"]), row["content_type"], row["file_name"])


# --- schedules (SCR-111) -----------------------------------------------------------------
class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    report_code: str
    params: Params = Field(default_factory=Params)
    frequency: Literal["daily", "weekly", "monthly"] = "weekly"
    hour: int = Field(default=6, ge=0, le=23)
    format: Format = "xlsx"
    destination: Literal["email", "signed_link"] = "signed_link"
    destination_ref: str | None = Field(default=None, max_length=320)


class SchedulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    enabled: bool | None = None
    frequency: Literal["daily", "weekly", "monthly"] | None = None
    hour: int | None = Field(default=None, ge=0, le=23)
    format: Format | None = None


def next_run(after: datetime, frequency: str, hour: int, tz: str) -> datetime:
    """Next run strictly after `after`, at `hour` local time: daily, Monday weekly, or the
    first of the month."""
    local = after.astimezone(ZoneInfo(tz))
    candidate = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    while True:
        if candidate > local and (
            frequency == "daily"
            or (frequency == "weekly" and candidate.weekday() == 0)
            or (frequency == "monthly" and candidate.day == 1)
        ):
            return candidate.astimezone(UTC)
        candidate = (candidate + timedelta(days=1)).replace(hour=hour)


SCHED = (
    "id, name, report_code, params, frequency, hour, timezone, format, destination, "
    "destination_ref, "
    "link_expires_at, last_run_at, next_run_at, enabled, revision"
)


def schedule_out(r) -> dict:
    out = dict(r)
    out["delivery"] = (
        "signed link"
        if r["destination"] == "signed_link"
        else "e-mail (not sent: no sender configured)"
    )
    return out


async def _tz(session, workspace) -> str:
    return (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()


@router.get("/report-schedules")
async def list_schedules(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    async with database(request).transaction(workspace) as session:
        rows = (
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
    return {"items": [schedule_out(r) for r in rows]}


@router.post("/report-schedules", status_code=201)
async def create_schedule(
    body: ScheduleBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    if body.report_code not in catalogue.REPORTS:
        raise AppError(422, "VALIDATION_ERROR", "Unknown report.")
    if body.destination == "email" and not body.destination_ref:
        raise AppError(422, "VALIDATION_ERROR", "Give the e-mail address for this schedule.")
    token = secrets.token_urlsafe(32) if body.destination == "signed_link" else None
    async with database(request).transaction(workspace) as session:
        tz = await _tz(session, workspace)
        row = (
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
                    {
                        "ws": workspace,
                        "name": body.name,
                        "code": body.report_code,
                        "params": body.params.model_dump_json(by_alias=True),
                        "freq": body.frequency,
                        "hour": body.hour,
                        "tz": tz,
                        "fmt": body.format,
                        "dest": body.destination,
                        "ref": body.destination_ref,
                        "hash": _hash(token) if token else None,
                        "expires": datetime.now(UTC) + timedelta(days=LINK_DAYS) if token else None,
                        "next": next_run(datetime.now(UTC), body.frequency, body.hour, tz),
                        "user": user["id"],
                    },
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="reports.schedule_created",
            trace_id=request.state.trace_id,
            entity_type="report_schedule",
            entity_id=str(row["id"]),
            after={"report": body.report_code, "destination": body.destination},
        )
    out = schedule_out(row)
    if token:
        out["link"] = f"/api/v1/exports/shared/{token}"  # shown once; stored hashed
    return out


async def _lock_schedule(session, workspace, schedule_id, revision):
    row = (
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
    if row is None or row["deleted_at"] is not None:
        raise AppError(404, "NOT_FOUND", "Schedule was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Schedule changed. Refresh before trying again.")
    return row


@router.patch("/report-schedules/{schedule_id}")
async def update_schedule(
    schedule_id: UUID,
    body: SchedulePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _lock_schedule(session, workspace, schedule_id, body.revision)
        merged = {**row, **changes}
        changes["next_run_at"] = next_run(
            datetime.now(UTC), merged["frequency"], merged["hour"], row["timezone"]
        )
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        out = (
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
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="reports.schedule_updated",
            trace_id=request.state.trace_id,
            entity_type="report_schedule",
            entity_id=str(schedule_id),
            after={k: str(v) for k, v in changes.items()},
        )
    return schedule_out(out)


@router.delete("/report-schedules/{schedule_id}", status_code=204)
async def delete_schedule(
    schedule_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    async with database(request).transaction(workspace) as session:
        await _lock_schedule(session, workspace, schedule_id, revision)
        await session.execute(
            text("""
            UPDATE rep.report_schedule SET deleted_at = now(), enabled = false,
              link_token_hash = NULL,
              revision = revision + 1, updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
            {"id": schedule_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="reports.schedule_deleted",
            trace_id=request.state.trace_id,
            entity_type="report_schedule",
            entity_id=str(schedule_id),
        )


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


@router.post("/report-schedules/{schedule_id}/renew-link")
async def renew_link(
    schedule_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    """A new token replaces the old one (the old link stops working at once)."""
    token = secrets.token_urlsafe(32)
    async with database(request).transaction(workspace) as session:
        row = await _lock_schedule(session, workspace, schedule_id, body.revision)
        if row["destination"] != "signed_link":
            raise AppError(422, "VALIDATION_ERROR", "This schedule does not deliver by link.")
        out = (
            (
                await session.execute(
                    text(f"""
            UPDATE rep.report_schedule SET link_token_hash = :h, link_expires_at = :exp,
              revision = revision + 1, updated_at = now() WHERE id = :id AND workspace_id = :ws
            RETURNING {SCHED}"""),
                    {
                        "h": _hash(token),
                        "exp": datetime.now(UTC) + timedelta(days=LINK_DAYS),
                        "id": schedule_id,
                        "ws": workspace,
                    },
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="reports.link_renewed",
            trace_id=request.state.trace_id,
            entity_type="report_schedule",
            entity_id=str(schedule_id),
        )
    return {**schedule_out(out), "link": f"/api/v1/exports/shared/{token}"}


@router.post("/report-schedules/run-due")
async def run_due(request: Request, workspace=Depends(selected_workspace), user=Depends(SCHEDULE)):
    """Run every enabled schedule whose time has come (the worker does this from M9)."""
    now = datetime.now(UTC)
    ran = []
    async with database(request).transaction(workspace) as session:
        due = (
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
        for s in due:
            f = Params.model_validate(s["params"]).filters()
            table, content, ctype, name = await session.run_sync(
                lambda conn, s=s, f=f: _render(
                    conn, workspace, user["id"], s["report_code"], f, s["format"]
                )
            )
            await _store(
                session,
                workspace,
                user["id"],
                s["report_code"],
                table.params,
                s["format"],
                table,
                content,
                ctype,
                name,
                s["id"],
            )
            await session.execute(
                text("""
                UPDATE rep.report_schedule SET last_run_at = :now, next_run_at = :next,
                  updated_at = now()
                WHERE id = :id AND workspace_id = :ws"""),
                {
                    "now": now,
                    "next": next_run(now, s["frequency"], s["hour"], s["timezone"]),
                    "id": s["id"],
                    "ws": workspace,
                },
            )
            ran.append(
                {
                    "schedule": s["name"],
                    "rows": len(table.rows),
                    "delivered": s["destination"] == "signed_link",
                }
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="reports.schedules_run",
            trace_id=request.state.trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after={"ran": len(ran)},
        )
    return {"ran": ran}


# --- finance: cashflow (SCR-112) and accounting export (SCR-113) -------------------------
@router.get("/finance/cashflow")
async def get_cashflow(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        start, end = report.resolve_period(
            f.period, today, report.first_day(conn, workspace, stores), f.start, f.end
        )
        res = cashflow.monthly(conn, workspace, stores, currency, start, end, today)
        entries = (
            conn.execute(
                text("""
            SELECT id, day, kind, amount, currency, note, revision FROM rep.cash_entry
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY day DESC LIMIT 200"""),
                {"ws": workspace},
            )
            .mappings()
            .all()
        )
        keys = (
            "opening",
            "payouts",
            "investments",
            "expenses",
            "goods",
            "dividends",
            "net",
            "closing",
        )
        return {
            "currency": currency,
            "from": start,
            "to": end,
            "fx_missing": res["fx_missing"],
            "rows": [
                {
                    "month": r["month"],
                    "complete": r["complete"],
                    **{k: money(r[k], currency) for k in keys},
                }
                for r in res["rows"]
            ],
            "forecast_next_net": money(res["forecast_next_net"], currency),
            "forecast_closing": money(res["forecast_closing"], currency),
            "entries": [{**dict(e), "amount": money(e["amount"], e["currency"])} for e in entries],
        }

    async with database(request).transaction(workspace) as session:
        return await session.run_sync(build)


class CashEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    kind: Literal["opening", "investment", "loan", "dividend", "other_in", "other_out"]
    amount: str = Field(pattern=r"^\d{1,14}(\.\d{1,4})?$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    note: str | None = Field(default=None, max_length=200)


@router.post("/finance/cashflow/entries", status_code=201)
async def add_cash_entry(
    body: CashEntry, request: Request, workspace=Depends(selected_workspace), user=Depends(FINANCE)
):
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("""
            INSERT INTO rep.cash_entry (workspace_id, day, kind, amount, currency, note, created_by)
            VALUES (:ws, :day, :kind, :amount, :cur, :note, :user)
            RETURNING id, day, kind, amount, currency, note, revision"""),
                    {
                        "ws": workspace,
                        "day": body.day,
                        "kind": body.kind,
                        "amount": Decimal(body.amount),
                        "cur": body.currency,
                        "note": body.note,
                        "user": user["id"],
                    },
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="finance.cash_entry_added",
            trace_id=request.state.trace_id,
            entity_type="cash_entry",
            entity_id=str(row["id"]),
            after=body.model_dump(mode="json"),
        )
    return {**dict(row), "amount": money(row["amount"], row["currency"])}


@router.delete("/finance/cashflow/entries/{entry_id}", status_code=204)
async def delete_cash_entry(
    entry_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(FINANCE),
):
    async with database(request).transaction(workspace) as session:
        n = (
            await session.execute(
                text("""
            UPDATE rep.cash_entry SET deleted_at = now(), revision = revision + 1
            WHERE id = :id AND workspace_id = :ws AND revision = :rev AND deleted_at IS NULL"""),
                {"id": entry_id, "ws": workspace, "rev": revision},
            )
        ).rowcount
        if not n:
            raise AppError(
                409, "REVISION_CONFLICT", "Entry changed or is gone. Refresh before trying again."
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="finance.cash_entry_deleted",
            trace_id=request.state.trace_id,
            entity_type="cash_entry",
            entity_id=str(entry_id),
        )


@router.get("/finance/accounts")
async def get_accounts(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        rows = dict(
            (
                await session.execute(
                    text("""
            SELECT pnl_line, account FROM rep.gl_account_map WHERE workspace_id = :ws"""),
                    {"ws": workspace},
                )
            ).all()
        )
    return {
        "items": [
            {"pnl_line": k, "default": v, "account": rows.get(k, v)}
            for k, v in cashflow.DEFAULT_ACCOUNTS.items()
        ]
    }


class Accounts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accounts: dict[str, str]


@router.put("/finance/accounts")
async def put_accounts(
    body: Accounts, request: Request, workspace=Depends(selected_workspace), user=Depends(FINANCE)
):
    unknown = set(body.accounts) - set(cashflow.DEFAULT_ACCOUNTS)
    if unknown or any(not 1 <= len(v.strip()) <= 120 for v in body.accounts.values()):
        raise AppError(422, "VALIDATION_ERROR", "Unknown P&L line or empty account name.")
    async with database(request).transaction(workspace) as session:
        for line, account in body.accounts.items():
            await session.execute(
                text("""
                INSERT INTO rep.gl_account_map (workspace_id, pnl_line, account, updated_by)
                VALUES (:ws, :line, :acc, :user)
                ON CONFLICT (workspace_id, pnl_line) DO UPDATE SET account = EXCLUDED.account,
                  updated_by = EXCLUDED.updated_by, updated_at = now(),
                  revision = rep.gl_account_map.revision + 1"""),
                {"ws": workspace, "line": line, "acc": account.strip(), "user": user["id"]},
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="finance.accounts_mapped",
            trace_id=request.state.trace_id,
            entity_type="gl_account_map",
            entity_id=str(workspace),
            after=body.accounts,
        )
    return await get_accounts(request, workspace, user)


@router.get("/finance/accounting-export")
async def accounting_export(
    request: Request,
    f: Annotated[Filters, Depends()],
    format: Literal["csv"] = "csv",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Journal CSV per month and store (CON-27 file export). QuickBooks and Tally import
    formats are open (DISC-23); only this documented generic layout is produced."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        start, end = report.resolve_period(
            f.period, today, report.first_day(conn, workspace, stores), f.start, f.end
        )
        accounts = dict(
            conn.execute(
                text("SELECT pnl_line, account FROM rep.gl_account_map WHERE workspace_id = :ws"),
                {"ws": workspace},
            ).all()
        )
        lines = cashflow.journal(conn, workspace, stores, currency, start, end, accounts)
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

    async with database(request).transaction(workspace) as session:
        content, name = await session.run_sync(build)
    return _download(content, "text/csv; charset=utf-8", name)
