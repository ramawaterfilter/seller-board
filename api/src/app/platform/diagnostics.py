"""Diagnostics (SCR-114, F-L07, REQ-156 / REQ-175) and privacy & history (SCR-101, F-L11,
REQ-160). Admin only (users.manage); writes get CSRF and the demo read-only guard from
require_permission. Sync jobs expose only their error_code, never provider error text.
Privacy requests are audit rows only (no table): the DPDP / GDPR 30-day clock starts at
the audit timestamp."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app.platform.audit import append_audit
from app.platform.http.deps import database, require_permission, selected_workspace
from app.profit.domain.calcs import freshness

router = APIRouter(tags=["diagnostics"])
MANAGE = require_permission("users.manage", product="*", market="*")
# Feeds, not event types: refunds arrive with orders, so "no refund today" is not staleness.
STORE_SOURCES = ("orders", "fees", "ad_spend", "connector")
PRIVACY_WINDOW = timedelta(days=30)
HOUR_US = Decimal(3_600_000_000)


def _rows(result):
    return [dict(r) for r in result.mappings().all()]


@router.get("/diagnostics/jobs")
async def jobs(
    request: Request,
    days: int = Query(7, ge=1, le=180),
    state: Literal["queued", "running", "succeeded", "failed", "cancelled"] | None = None,
    connector_id: UUID | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    where, params = "", {"ws": workspace, "days": days}
    if state:
        where += " AND j.state = :state"
        params["state"] = state
    if connector_id:
        where += " AND j.connector_id = :connector"
        params["connector"] = connector_id
    async with database(request).transaction(workspace) as session:
        as_of = (await session.execute(text("SELECT now()"))).scalar_one()
        items = _rows(
            await session.execute(
                text(f"""
                SELECT j.id, j.connector_id, c.config->>'shop_domain' AS connector_name,
                       c.store_id, s.name AS store_name, j.job_type, j.state, j.queued_at,
                       j.started_at, j.finished_at,
                       floor(EXTRACT(EPOCH FROM j.finished_at - j.started_at))::int
                         AS duration_seconds,
                       j.produced_raw_count AS records, j.error_code
                FROM ing.sync_job j
                JOIN ing.connector c ON c.id = j.connector_id AND c.workspace_id = j.workspace_id
                LEFT JOIN ws.store s ON s.id = c.store_id AND s.workspace_id = j.workspace_id
                WHERE j.workspace_id = :ws AND j.queued_at >= now() - make_interval(days => :days)
                {where}
                ORDER BY j.queued_at DESC LIMIT 100"""),
                params,
            )
        )
    return {"as_of": as_of, "items": items}


def _source(source: str, last, as_of: datetime, max_age: Decimal) -> dict:
    if last is None:  # never 0: a source with no rows is MISSING (CALC-013)
        return {"source": source, "last": None, "age_hours": None, "status": "MISSING"}
    # Integer microseconds keep this exact; a date source at end of today is clamped to 0.
    age = max(Decimal((as_of - last) // timedelta(microseconds=1)) / HOUR_US, Decimal(0))
    return {
        "source": source,
        "last": last,
        "age_hours": format(age.quantize(Decimal("0.0001")), "f"),
        "status": freshness(age, max_age),
    }


@router.get("/diagnostics/freshness")
async def data_freshness(
    request: Request,
    max_age_hours: int = Query(24, ge=1, le=720),
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    async with database(request).transaction(workspace) as session:
        as_of = (await session.execute(text("SELECT now()"))).scalar_one()
        # Date sources count as the end of that day: day + 1 at 00:00 in the store timezone.
        stores = _rows(
            await session.execute(
                text("""
                SELECT s.id AS store_id, s.name AS store_name, s.channel, s.timezone,
                  (SELECT max(o.order_ts) FROM ledger.order_header o
                    WHERE o.workspace_id = s.workspace_id AND o.store_id = s.id) AS orders,
                  (SELECT max(f.posted_ts) FROM ledger.fee_event f
                    WHERE f.workspace_id = s.workspace_id AND f.store_id = s.id) AS fees,
                  (SELECT (max(a.day) + 1)::timestamp AT TIME ZONE s.timezone
                     FROM ads.ad_spend_day a
                    WHERE a.workspace_id = s.workspace_id AND a.store_id = s.id) AS ad_spend,
                  (SELECT max(c.last_success_at) FROM ing.connector c
                    WHERE c.workspace_id = s.workspace_id AND c.store_id = s.id) AS connector
                FROM ws.store s WHERE s.workspace_id = :ws AND s.active ORDER BY s.name"""),
                {"ws": workspace},
            )
        )
        # Shared reference rates (workspace_id NULL) apply to every workspace; RLS adds them.
        fx = (
            await session.execute(
                text("""SELECT (max(rate_date) + 1)::timestamp AT TIME ZONE 'UTC'
                        FROM ws.currency_rate
                        WHERE workspace_id = :ws OR workspace_id IS NULL"""),
                {"ws": workspace},
            )
        ).scalar_one()
    max_age = Decimal(max_age_hours)
    return {
        "as_of": as_of,
        "max_age_hours": max_age_hours,
        "stores": [
            {k: s[k] for k in ("store_id", "store_name", "channel", "timezone")}
            | {"sources": [_source(src, s[src], as_of, max_age) for src in STORE_SOURCES]}
            for s in stores
        ],
        "workspace": [_source("fx_rates", fx, as_of, max_age)],
    }


@router.get("/audit-log")
async def audit_log(
    request: Request,
    entity_type: str | None = Query(None, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    before_id: int | None = Query(None, ge=1),
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    where, params = "", {"ws": workspace, "limit": limit + 1}
    if entity_type:
        where += " AND a.entity_type = :entity_type"
        params["entity_type"] = entity_type
    if before_id:
        where += " AND a.id < :before_id"
        params["before_id"] = before_id
    async with database(request).transaction(workspace) as session:
        items = _rows(
            await session.execute(
                text(f"""
                SELECT a.id, a.occurred_at, a.action, a.entity_type, a.entity_id,
                       u.email AS actor_email, a.actor_kind, a.before, a.after, a.trace_id
                FROM platform.audit_log a LEFT JOIN ws."user" u ON u.id = a.actor_user_id
                WHERE a.workspace_id = :ws {where}
                ORDER BY a.id DESC LIMIT :limit"""),
                params,
            )
        )
    more = len(items) > limit
    items = items[:limit]
    return {"items": items, "next_before_id": items[-1]["id"] if more else None}


class PrivacyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["export", "deletion"]
    note: str = Field("", max_length=500)

    @field_validator("note")
    @classmethod
    def _no_control(cls, value: str) -> str:
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ValueError("must not contain control characters")
        return value


@router.post("/privacy-requests", status_code=201)
async def create_privacy_request(
    body: PrivacyBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(MANAGE),
):
    request_id = uuid4()
    async with database(request).transaction(workspace) as session:
        # now() is the transaction time, the same instant the audit row's occurred_at gets.
        requested_at = (await session.execute(text("SELECT now()"))).scalar_one()
        due_by = (requested_at + PRIVACY_WINDOW).isoformat()
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action=f"privacy.{body.kind}_requested",
            trace_id=request.state.trace_id,
            entity_type="privacy_request",
            entity_id=str(request_id),
            after={"kind": body.kind, "note": body.note, "due_by": due_by},
        )
    return {
        "id": request_id,
        "kind": body.kind,
        "note": body.note,
        "requested_at": requested_at,
        "due_by": due_by,
    }


@router.get("/privacy-requests")
async def privacy_requests(
    request: Request, workspace=Depends(selected_workspace), user=Depends(MANAGE)
):
    async with database(request).transaction(workspace) as session:
        items = _rows(
            await session.execute(
                text("""
                SELECT entity_id AS id, after->>'kind' AS kind, after->>'note' AS note,
                       occurred_at AS requested_at, after->>'due_by' AS due_by
                FROM platform.audit_log a
                WHERE workspace_id = :ws AND entity_type = 'privacy_request'
                ORDER BY a.id DESC"""),
                {"ws": workspace},
            )
        )
    return {"items": items}
