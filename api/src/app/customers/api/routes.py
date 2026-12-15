"""Customer economics API (WP-14; SCR-050/051/052/132). Reads need profit.read (customer
value is profit data); cycle settings need costing.write. Buyers appear only as pseudonyms
(market + hashed id prefix). No attribution, campaigns or contact data (v0.3)."""

import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.customers.domain import ltv
from app.customers.repo import read
from app.customers.service import facts
from app.errors import AppError
from app.platform.audit import append_audit
from app.profit.api.routes import Filters  # shared report filter parameters
from app.profit.service import report
from app.workspace.api.deps import database, require_permission, selected_workspace

router = APIRouter(prefix="/customers", tags=["customers"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
Q4 = Decimal("0.0001")
WINDOWS = {"short": (3, 6, 12, 24), "long": (12, 24, 36, 48)}


def money(v, currency):
    if v is None:
        return None
    return {
        "amount": format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f"),
        "currency": currency,
    }


def ratio(v):
    return None if v is None else format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")


def months_back(end: date, months: int) -> date:
    """First day of a trailing window of `months` calendar months ending on `end`."""
    y, m = divmod(end.year * 12 + end.month - 1 - months, 12)
    m += 1
    return date(y, m, min(end.day, calendar.monthrange(y, m)[1])) + timedelta(days=1)


def pseudonym(buyer) -> str:
    return f"BUY-{buyer[0]}-{buyer[1][:8].upper()}"


async def _run(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return await session.run_sync(fn)


def _scope(conn, workspace, user, f: Filters, window: str):
    stores, currency, today = report.context(
        conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
    )
    if window == "current":
        start, end = report.resolve_period(
            f.period, today, report.first_day(conn, workspace, stores), f.start, f.end
        )
    else:
        end = today
        start = months_back(end, int(window))
    return stores, currency, today, start, end


def _envelope(stores, currency, start, end, h: facts.History, today) -> dict:
    return {
        "currency": currency,
        "from": start,
        "to": end,
        "as_of": today,
        "history_from": h.start,
        "history_incomplete": h.start is None or start < h.start,
        "unknown_buyer_orders": h.unknown,
        "flags": ["FX_MISSING"] if h.fx_missing else [],
        "stores": [{"id": s["id"], "name": s["name"], "market": s["market"]} for s in stores],
    }


Window = Literal["current", "3", "6", "12", "24", "36", "48"]


@router.get("/ltv")
async def ltv_overview(
    request: Request,
    f: Annotated[Filters, Depends()],
    window: Window = "current",
    products: Literal["short", "long"] = "short",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-050: CALC-084 window set, the buyers in it and product value per trailing window
    (CALC-033); windows reaching before the available history are flagged incomplete."""

    def build(conn):
        stores, currency, today, start, end = _scope(conn, workspace, user, f, window)
        h = facts.history(conn, workspace, stores, end, currency)
        body = _envelope(stores, currency, start, end, h, today)
        s = ltv.window_set(h.orders, h.first_day, start, end, facts.spend_between(h, start, end))
        body["kpis"] = {
            "customers": s["customers"],
            "new_customers": s["new_customers"],
            "sales_per_customer": money(s["sales_per_customer"], currency),
            "units_per_customer": ratio(s["units_per_customer"]),
            "orders_per_customer": ratio(s["orders_per_customer"]),
            "profit_per_customer": money(s["profit_per_customer"], currency),
            "repurchase_rate": ratio(s["repurchase_rate"]),
            "avg_days_between_orders": ratio(s["avg_days_between_orders"]),
            "cac": money(s["cac"], currency),
            "roas": ratio(s["roas"]),
            "poas": ratio(s["poas"]),
        }
        per: dict = defaultdict(
            lambda: {"orders": 0, "units": 0, "sales": Decimal(0), "profit": Decimal(0)}
        )
        seen: dict = {}
        for o in h.orders:
            if not o.buyer or not start <= o.day <= end:
                continue
            p = per[o.buyer]
            p["orders"] += 1
            p["units"] += o.units
            p["sales"] = None if p["sales"] is None or o.sales is None else p["sales"] + o.sales
            p["profit"] = (
                None if p["profit"] is None or o.profit is None else p["profit"] + o.profit
            )
            first, last = seen.get(o.buyer, (o.day, o.day))
            seen[o.buyer] = (min(first, o.day), max(last, o.day))
            p["meta"] = h.meta[o.order_id]
        top = sorted(per.items(), key=lambda kv: kv[1]["sales"] or Decimal(-1), reverse=True)[:100]
        body["buyers"] = [
            {
                "buyer": pseudonym(b),
                "market": b[0],
                "store": p["meta"]["store"],
                "channel": p["meta"]["channel"],
                "orders": p["orders"],
                "units": p["units"],
                "sales": money(p["sales"], currency),
                "profit": money(p["profit"], currency),
                "first_purchase": h.first_day[b],
                "last_purchase": seen[b][1],
                "label": ltv.repeat_label([b] * p["orders"], None)["label"],
            }
            for b, p in top
        ]
        body["buyer_total"] = len(per)
        windows = WINDOWS[products]
        rows: dict = {}
        for months in windows:
            w_start = months_back(end, months)
            acc: dict = defaultdict(
                lambda: {
                    "buyers": set(),
                    "orders": set(),
                    "units": 0,
                    "sales": Decimal(0),
                    "profit": Decimal(0),
                }
            )
            for o in h.orders:
                if not o.buyer or not w_start <= o.day <= end:
                    continue
                for variant, units, sales, profit in o.lines:
                    a = acc[variant]
                    a["buyers"].add(o.buyer)
                    a["orders"].add(o.order_id)
                    a["units"] += units
                    a["sales"] = None if a["sales"] is None or sales is None else a["sales"] + sales
                    a["profit"] = (
                        None if a["profit"] is None or profit is None else a["profit"] + profit
                    )
            for variant, a in acc.items():
                n = len(a["buyers"])
                label = h.labels.get(variant, {})
                row = rows.setdefault(
                    variant,
                    {
                        "key": str(variant),
                        "label": label.get("title"),
                        "sku": label.get("sku"),
                        "windows": {},
                    },
                )
                row["windows"][str(months)] = {
                    "buyers": n,
                    "sales_per_buyer": money(ltv.ratio(a["sales"], n), currency),
                    "units_per_buyer": ratio(ltv.ratio(Decimal(a["units"]), n)),
                    "orders_per_buyer": ratio(ltv.ratio(Decimal(len(a["orders"])), n)),
                    "profit_per_buyer": money(ltv.ratio(a["profit"], n), currency),
                    "incomplete_history": h.start is None or w_start < h.start,
                }
        body["product_windows"] = [str(m) for m in windows]
        body["products"] = sorted(rows.values(), key=lambda r: r["label"] or "")
        return body

    return await _run(request, workspace, build)


@router.get("/cohorts")
async def cohort_table(
    request: Request,
    f: Annotated[Filters, Depends()],
    metric: Literal["retention", "sales", "contribution"] = "retention",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-051: acquisition-month cohorts up to today (CALC-033..036). CAC uses all
    advertising in the cohort month (no attribution); payback counts the acquisition month
    as month 1 on contribution before ads; incomplete months are IMMATURE."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        h = facts.history(conn, workspace, stores, today, currency)
        by_month: dict = defaultdict(Decimal)
        for day, v in h.spend.items():
            by_month[day.strftime("%Y-%m")] += v
        rows = ltv.cohorts(h.orders, h.first_day, today, dict(by_month), metric)
        body = _envelope(stores, currency, h.start or today, today, h, today)
        cell = (lambda v: ratio(v)) if metric == "retention" else (lambda v: money(v, currency))
        body["metric"] = metric
        body["cohorts"] = [
            {
                "cohort": r["cohort"],
                "new_buyers": r["new_buyers"],
                "acquisition_spend": money(r["acquisition_spend"], currency),
                "cac": money(r["cac"], currency),
                "repeat_rate": ratio(r["repeat_rate"]),
                "median_days_to_second": ratio(r["median_days_to_second"]),
                "payback_month": r["payback_month"],
                "payback_flag": r["payback_flag"],
                "cells": [c if c == "IMMATURE" else cell(c) for c in r["cells"]],
            }
            for r in rows
        ]
        return body

    return await _run(request, workspace, build)


@router.get("/repeat")
async def repeat_report(
    request: Request,
    f: Annotated[Filters, Depends()],
    window: Window = "current",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-052 by brand: buyers, repeat buyers (2+ orders in the window), orders per repeat
    buyer, and repeat sales (each buyer's 2nd and later orders ever). Repeat orders are never
    labelled subscriptions: no contract source is connected (REQ-172, F-F04 CONDITIONAL)."""

    def build(conn):
        stores, currency, today, start, end = _scope(conn, workspace, user, f, window)
        h = facts.history(conn, workspace, stores, end, currency)
        body = _envelope(stores, currency, start, end, h, today)
        rank: dict = {}
        for o in sorted((o for o in h.orders if o.buyer), key=lambda o: (o.day, o.order_id)):
            rank[o.order_id] = rank.get(o.buyer, 0) + 1
            rank[o.buyer] = rank[o.order_id]
        groups: dict = defaultdict(
            lambda: {"orders": defaultdict(int), "sales": Decimal(0), "repeat": Decimal(0)}
        )
        for o in h.orders:
            if not o.buyer or not start <= o.day <= end:
                continue
            g = groups[h.meta[o.order_id]["brand"]]
            g["orders"][o.buyer] += 1
            g["sales"] = None if g["sales"] is None or o.sales is None else g["sales"] + o.sales
            if rank[o.order_id] >= 2:
                g["repeat"] = (
                    None if g["repeat"] is None or o.sales is None else g["repeat"] + o.sales
                )
        body["brands"] = []
        for brand, g in sorted(groups.items()):
            buyers = len(g["orders"])
            repeaters = [n for n in g["orders"].values() if n >= 2]
            body["brands"].append(
                {
                    "brand": brand,
                    "buyers": buyers,
                    "repeat_buyers": len(repeaters),
                    "repeat_rate": ratio(ltv.ratio(Decimal(len(repeaters)), buyers)),
                    "orders_per_repeat_buyer": ratio(
                        ltv.ratio(Decimal(sum(repeaters)), len(repeaters))
                    ),
                    "sales": money(g["sales"], currency),
                    "repeat_sales": money(g["repeat"], currency),
                    "repeat_share": ratio(ltv.ratio(g["repeat"], g["sales"])),
                }
            )
        body["subscriptions"] = {"source": None, "label": "REPEAT_ORDERS"}
        return body

    return await _run(request, workspace, build)


@router.get("/replenishment")
async def replenishment(
    request: Request,
    f: Annotated[Filters, Depends()],
    horizon: Annotated[int, Query(ge=0, le=180)] = 30,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """SCR-132 / CALC-106: per configured product, buyers whose next purchase falls due
    within `horizon` days (or is overdue and not yet repurchased) and the repurchase rate
    over purchases whose cycle plus grace has already passed."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        cycles = read.cycles(conn, workspace)
        h = facts.history(conn, workspace, stores, today, currency) if cycles else None
        body = {"as_of": today, "horizon": horizon, "cycles": cycles, "products": [], "due": []}
        if not h:
            return body
        purchases: dict = defaultdict(list)
        for o in h.orders:
            if o.buyer:
                for variant, *_ in o.lines:
                    purchases[(variant, o.buyer)].append(o.day)
        for c in cycles:
            due_n = repurchased = 0
            for (variant, buyer), days in purchases.items():
                if variant != c["variant_id"]:
                    continue
                days = sorted(set(days))
                for i, day in enumerate(days):
                    due = ltv.due_date(day, c["cycle_days"])
                    if due + timedelta(days=c["grace_days"]) <= today:
                        due_n += 1
                        nxt = days[i + 1] if i + 1 < len(days) else None
                        repurchased += nxt is not None and nxt <= due + timedelta(
                            days=c["grace_days"]
                        )
                last = days[-1]
                due = ltv.due_date(last, c["cycle_days"])
                if due <= today + timedelta(days=horizon):
                    body["due"].append(
                        {
                            "buyer": pseudonym(buyer),
                            "market": buyer[0],
                            "sku": c["sku"],
                            "title": c["title"],
                            "last_purchase": last,
                            "due_date": due,
                            "status": "overdue" if due < today else "due",
                            "days": (due - today).days,
                        }
                    )
            body["products"].append(
                {
                    "variant_id": c["variant_id"],
                    "sku": c["sku"],
                    "title": c["title"],
                    "cycle_days": c["cycle_days"],
                    "grace_days": c["grace_days"],
                    "buyers_due": due_n,
                    "repurchased": repurchased,
                    "repurchase_rate": ratio(ltv.repurchase_rate(due_n, repurchased)),
                }
            )
        # Closest to today first: just overdue and soon due before long-lapsed buyers.
        body["due"].sort(key=lambda d: (abs(d["days"]), d["due_date"], d["buyer"]))
        return body

    return await _run(request, workspace, build)


class CycleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    variant_id: UUID
    cycle_days: int = Field(ge=1, le=1095)
    grace_days: int = Field(default=14, ge=0, le=365)


class CyclePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    cycle_days: int | None = Field(default=None, ge=1, le=1095)
    grace_days: int | None = Field(default=None, ge=0, le=365)


COLUMNS = "id, variant_id, cycle_days, grace_days, revision"


@router.post("/replenishment-cycles", status_code=201)
async def create_cycle(
    body: CycleBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    async with database(request).transaction(workspace) as session:
        exists = (
            await session.execute(
                text("""
            SELECT EXISTS (SELECT 1 FROM cost.product_variant
                           WHERE id = :v AND workspace_id = :ws)"""),
                {"v": body.variant_id, "ws": workspace},
            )
        ).scalar_one()
        if not exists:
            raise AppError(404, "NOT_FOUND", "Product was not found.")
        taken = (
            await session.execute(
                text("""
            SELECT EXISTS (SELECT 1 FROM cust.replenishment_cycle
              WHERE workspace_id = :ws AND variant_id = :v AND deleted_at IS NULL)"""),
                {"v": body.variant_id, "ws": workspace},
            )
        ).scalar_one()
        if taken:
            raise AppError(409, "CYCLE_EXISTS", "This product already has a replenishment cycle.")
        row = (
            (
                await session.execute(
                    text(f"""
            INSERT INTO cust.replenishment_cycle (workspace_id, variant_id, cycle_days, grace_days,
              created_by)
            VALUES (:ws, :v, :cycle, :grace, :user) RETURNING {COLUMNS}"""),
                    {
                        "ws": workspace,
                        "v": body.variant_id,
                        "cycle": body.cycle_days,
                        "grace": body.grace_days,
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
            action="replenishment_cycle.created",
            trace_id=request.state.trace_id,
            entity_type="replenishment_cycle",
            entity_id=str(row["id"]),
            after={
                "variant_id": str(body.variant_id),
                "cycle_days": body.cycle_days,
                "grace_days": body.grace_days,
            },
        )
    return dict(row)


async def _locked(session, workspace, cycle_id, revision):
    row = (
        (
            await session.execute(
                text(f"""
        SELECT {COLUMNS} FROM cust.replenishment_cycle
        WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"""),
                {"id": cycle_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Cycle was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Cycle changed. Refresh before trying again.")
    return row


@router.patch("/replenishment-cycles/{cycle_id}")
async def update_cycle(
    cycle_id: UUID,
    body: CyclePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _locked(session, workspace, cycle_id, body.revision)
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        updated = (
            (
                await session.execute(
                    text(f"""
            UPDATE cust.replenishment_cycle SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING {COLUMNS}"""),
                    {**changes, "id": cycle_id, "ws": workspace},
                )
            )
            .mappings()
            .one()
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="replenishment_cycle.updated",
            trace_id=request.state.trace_id,
            entity_type="replenishment_cycle",
            entity_id=str(cycle_id),
            before={k: row[k] for k in changes},
            after=changes,
        )
    return dict(updated)


@router.delete("/replenishment-cycles/{cycle_id}", status_code=204)
async def delete_cycle(
    cycle_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        await _locked(session, workspace, cycle_id, revision)
        await session.execute(
            text("""
            UPDATE cust.replenishment_cycle SET deleted_at = now(), revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
            {"id": cycle_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="replenishment_cycle.deleted",
            trace_id=request.state.trace_id,
            entity_type="replenishment_cycle",
            entity_id=str(cycle_id),
        )
