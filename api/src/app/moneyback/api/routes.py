"""Money Back API (WP-16; SCR-070..073). Reads need profit.read; scans, claims and credits
need moneyback.write (CSRF, demo read-only, audit, revisions). Claims are manual records:
nothing is sent to a 3PL, courier or marketplace. Credits are tracked per claim and are not
booked into the P&L (they arrive in the ledger through settlements)."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.errors import AppError
from app.moneyback.domain import claims as calc
from app.moneyback.service import scan as scanner
from app.platform.audit import append_audit
from app.profit.api.routes import Filters  # shared report filter parameters
from app.profit.service import report
from app.workspace.api.deps import database, require_permission, selected_workspace

router = APIRouter(prefix="/moneyback", tags=["moneyback"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("moneyback.write", product="*", market="*")
Q4 = Decimal("0.0001")
AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"
TYPES = {
    "lost-damaged": ("lost", "damaged"),
    "returns": ("return_not_received", "refund_without_return"),
    "fee-changes": ("fee_overcharge_weight", "fee_overcharge_dimension"),
}
CANDIDATE = (
    "c.id, c.candidate_type, c.counterparty, c.claimable, c.variant_id, v.variant_sku AS sku, "
    "p.title, c.order_external_id, c.reference, c.event_day, c.eligibility_deadline, c.qty, "
    "c.unit_cost, c.estimated_amount, c.currency, c.status, c.revision, s.name AS store, "
    "w.code AS warehouse"
)


def money(v, currency):
    if v is None or currency is None:
        return None
    amount = format(Decimal(v).quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
    return {"amount": amount, "currency": currency}


def candidate_out(r, today: date) -> dict:
    out = {
        k: r[k]
        for k in (
            "id",
            "candidate_type",
            "counterparty",
            "claimable",
            "variant_id",
            "sku",
            "title",
            "order_external_id",
            "reference",
            "event_day",
            "eligibility_deadline",
            "qty",
            "status",
            "revision",
            "store",
            "warehouse",
        )
    }
    out["unit_cost"] = money(r["unit_cost"], r["currency"])
    out["estimated_amount"] = money(r["estimated_amount"], r["currency"])
    deadline = r["eligibility_deadline"]
    out["days_left"] = None if deadline is None else (deadline - today).days
    return out


async def _today(session, workspace) -> date:
    tz = (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()
    return report.today_in(tz)


@router.post("/scan")
async def run_scan(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    def build(conn):
        stores, _, today = report.context(
            conn, workspace, user["id"], f.entity, f.channel, f.store, f.currency
        )
        found = scanner.scan(conn, workspace, stores, today)
        return scanner.persist(conn, workspace, found, today)

    async with database(request).transaction(workspace) as session:
        result = await session.run_sync(build)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="moneyback.scanned",
            trace_id=request.state.trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after=result,
        )
    return result


@router.get("/candidates")
async def list_candidates(
    request: Request,
    group: Literal["lost-damaged", "returns", "fee-changes", "all"] = "all",
    status: str = "open",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    types = sum(TYPES.values(), ()) if group == "all" else TYPES[group]
    async with database(request).transaction(workspace) as session:
        today = await _today(session, workspace)
        rows = (
            (
                await session.execute(
                    text(f"""
            SELECT {CANDIDATE} FROM mb.reimbursement_candidate c
            LEFT JOIN cost.product_variant v ON v.id = c.variant_id
            LEFT JOIN cost.product p ON p.id = v.product_id
            LEFT JOIN ws.store s ON s.id = c.store_id
            LEFT JOIN inv.warehouse w ON w.id = c.warehouse_id
            WHERE c.workspace_id = :ws AND c.candidate_type = ANY(:types)
              AND (:status = '' OR c.status = :status)
            ORDER BY c.eligibility_deadline NULLS LAST, c.estimated_amount DESC NULLS LAST
            LIMIT 500"""),
                    {"ws": workspace, "types": list(types), "status": status},
                )
            )
            .mappings()
            .all()
        )
    items = [candidate_out(r, today) for r in rows]
    totals: dict = {}
    for r in rows:
        if r["estimated_amount"] is not None and r["claimable"]:
            totals[r["currency"]] = totals.get(r["currency"], Decimal(0)) + r["estimated_amount"]
    return {
        "as_of": today,
        "items": items,
        "claimable_totals": [money(v, k) for k, v in sorted(totals.items())],
    }


class CandidatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    status: Literal["open", "ignored"]


@router.patch("/candidates/{candidate_id}")
async def update_candidate(
    candidate_id: UUID,
    body: CandidatePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    async with database(request).transaction(workspace) as session:
        row = (
            (
                await session.execute(
                    text("""
            SELECT status, revision FROM mb.reimbursement_candidate
            WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                    {"id": candidate_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AppError(404, "NOT_FOUND", "Candidate was not found.")
        if row["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Candidate changed. Refresh before trying again."
            )
        if row["status"] not in ("open", "ignored"):
            raise AppError(422, "CANDIDATE_LOCKED", "Claimed or expired candidates cannot change.")
        await session.execute(
            text("""
            UPDATE mb.reimbursement_candidate SET status = :s, revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
            {"s": body.status, "id": candidate_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="moneyback.candidate_" + body.status,
            trace_id=request.state.trace_id,
            entity_type="reimbursement_candidate",
            entity_id=str(candidate_id),
            before={"status": row["status"]},
            after={"status": body.status},
        )
    return {"id": candidate_id, "status": body.status, "revision": row["revision"] + 1}


class ClaimBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int  # the candidate's
    claimed_amount: str = Field(pattern=AMOUNT)
    case_reference: str | None = Field(default=None, max_length=120)
    policy_version: str | None = Field(default=None, max_length=120)
    evidence_note: str | None = Field(default=None, max_length=1000)
    deadline: date | None = None


@router.post("/candidates/{candidate_id}/claims", status_code=201)
async def file_claim(
    candidate_id: UUID,
    body: ClaimBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """A manual filing record (no provider call): the candidate becomes 'claimed'."""
    async with database(request).transaction(workspace) as session:
        cand = (
            (
                await session.execute(
                    text("""
            SELECT status, revision, currency, claimable, eligibility_deadline
            FROM mb.reimbursement_candidate WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                    {"id": candidate_id, "ws": workspace},
                )
            )
            .mappings()
            .one_or_none()
        )
        if cand is None:
            raise AppError(404, "NOT_FOUND", "Candidate was not found.")
        if cand["revision"] != body.revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Candidate changed. Refresh before trying again."
            )
        if cand["status"] != "open" or not cand["claimable"] or cand["currency"] is None:
            raise AppError(
                422, "NOT_CLAIMABLE", "Only open, claimable, valued candidates can be claimed."
            )
        today = await _today(session, workspace)
        claim = (
            await session.execute(
                text("""
            INSERT INTO mb.claim (workspace_id, candidate_id, case_reference, policy_version,
              evidence_note, deadline, filed_on, filed_by, claimed_amount, currency)
            VALUES (:ws, :c, :ref, :policy, :evidence, :deadline, :today, :user, :amount, :cur)
            RETURNING id"""),
                {
                    "ws": workspace,
                    "c": candidate_id,
                    "ref": body.case_reference,
                    "policy": body.policy_version,
                    "evidence": body.evidence_note,
                    "deadline": body.deadline or cand["eligibility_deadline"],
                    "today": today,
                    "user": user["id"],
                    "amount": Decimal(body.claimed_amount),
                    "cur": cand["currency"],
                },
            )
        ).scalar_one()
        await session.execute(
            text("""
            UPDATE mb.reimbursement_candidate SET status = 'claimed', revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
            {"id": candidate_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="moneyback.claim_filed",
            trace_id=request.state.trace_id,
            entity_type="claim",
            entity_id=str(claim),
            after={"candidate": str(candidate_id), "amount": body.claimed_amount},
        )
        return await _claim(session, workspace, claim, today)


async def _claim(session, workspace, claim_id, today: date) -> dict:
    row = (
        (
            await session.execute(
                text("""
        SELECT k.*, c.candidate_type, c.counterparty, c.qty, c.unit_cost, c.reference,
               c.order_external_id, v.variant_sku AS sku
        FROM mb.claim k JOIN mb.reimbursement_candidate c ON c.id = k.candidate_id
        LEFT JOIN cost.product_variant v ON v.id = c.variant_id
        WHERE k.id = :id AND k.workspace_id = :ws"""),
                {"id": claim_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Claim was not found.")
    credits = (
        (
            await session.execute(
                text("""
        SELECT id, amount, units, received_on, reference FROM mb.claim_credit
        WHERE claim_id = :id AND workspace_id = :ws ORDER BY received_on, created_at"""),
                {"id": claim_id, "ws": workspace},
            )
        )
        .mappings()
        .all()
    )
    cur = row["currency"]
    real = calc.realization(Decimal(row["claimed_amount"]), [Decimal(c["amount"]) for c in credits])
    units = sum(c["units"] or 0 for c in credits)
    gap = None
    if row["unit_cost"] is not None and units:  # CALC-068 on the units actually reimbursed
        per_unit = real["realized_total"] / units
        gap = calc.reimbursement_gap(Decimal(row["unit_cost"]), per_unit, units)
    return {
        **{
            k: row[k]
            for k in (
                "id",
                "candidate_id",
                "candidate_type",
                "counterparty",
                "sku",
                "reference",
                "order_external_id",
                "case_reference",
                "policy_version",
                "evidence_note",
                "appeal_note",
                "deadline",
                "filed_on",
                "status",
                "revision",
                "qty",
            )
        },
        "claimed_amount": money(row["claimed_amount"], cur),
        "realized": money(real["realized_total"], cur),
        "open": money(real["open"], cur),
        "realization_rate": None
        if real["rate"] is None
        else format(real["rate"].quantize(Q4), "f"),
        "reimbursement_gap": money(gap, cur),
        "age_days": (today - row["filed_on"]).days,
        "credits": [{**dict(c), "amount": money(c["amount"], cur)} for c in credits],
    }


@router.get("/claims")
async def list_claims(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    async with database(request).transaction(workspace) as session:
        today = await _today(session, workspace)
        ids = (
            (
                await session.execute(
                    text("""
            SELECT id FROM mb.claim WHERE workspace_id = :ws
            ORDER BY filed_on DESC, id LIMIT 500"""),
                    {"ws": workspace},
                )
            )
            .scalars()
            .all()
        )
        items = [await _claim(session, workspace, i, today) for i in ids]
    by_cur: dict = {}
    for c in items:
        t = by_cur.setdefault(c["claimed_amount"]["currency"], [Decimal(0), Decimal(0)])
        t[0] += Decimal(c["claimed_amount"]["amount"])
        t[1] += Decimal(c["realized"]["amount"])
    totals = [
        {
            "claimed": money(a, k),
            "realized": money(b, k),
            "rate": None if a == 0 else format((b / a).quantize(Q4), "f"),
        }
        for k, (a, b) in sorted(by_cur.items())
    ]
    return {"as_of": today, "items": items, "totals": totals}


class ClaimPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    status: Literal["appealed", "rejected", "withdrawn"] | None = None
    case_reference: str | None = Field(default=None, max_length=120)
    appeal_note: str | None = Field(default=None, max_length=1000)
    evidence_note: str | None = Field(default=None, max_length=1000)


async def _lock_claim(session, workspace, claim_id, revision):
    row = (
        (
            await session.execute(
                text("""
        SELECT status, revision, claimed_amount, currency FROM mb.claim
        WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                {"id": claim_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Claim was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Claim changed. Refresh before trying again.")
    return row


@router.patch("/claims/{claim_id}")
async def update_claim(
    claim_id: UUID,
    body: ClaimPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with database(request).transaction(workspace) as session:
        row = await _lock_claim(session, workspace, claim_id, body.revision)
        if changes.get("status") == "appealed" and row["status"] != "rejected":
            raise AppError(422, "CLAIM_TRANSITION", "Only a rejected claim can be appealed.")
        if row["status"] in ("realized", "withdrawn") and "status" in changes:
            raise AppError(
                422, "CLAIM_TRANSITION", "Realized or withdrawn claims cannot change status."
            )
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        await session.execute(
            text(f"""
            UPDATE mb.claim SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
            {**changes, "id": claim_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="moneyback.claim_updated",
            trace_id=request.state.trace_id,
            entity_type="claim",
            entity_id=str(claim_id),
            before={"status": row["status"]},
            after=changes,
        )
        return await _claim(session, workspace, claim_id, await _today(session, workspace))


class CreditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    amount: str = Field(pattern=AMOUNT)
    units: int | None = Field(default=None, ge=1, le=10**7)
    received_on: date
    reference: str | None = Field(default=None, max_length=120)


@router.post("/claims/{claim_id}/credits", status_code=201)
async def add_credit(
    claim_id: UUID,
    body: CreditBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Record a reimbursement received (CALC-044): the claim becomes partial or realized."""
    amount = Decimal(body.amount)
    if amount <= 0:
        raise AppError(422, "VALIDATION_ERROR", "A credit must be above zero.")
    async with database(request).transaction(workspace) as session:
        row = await _lock_claim(session, workspace, claim_id, body.revision)
        if row["status"] in ("withdrawn",):
            raise AppError(422, "CLAIM_TRANSITION", "Withdrawn claims take no credits.")
        await session.execute(
            text("""
            INSERT INTO mb.claim_credit (workspace_id, claim_id, amount, currency, units,
              received_on, reference, created_by)
            VALUES (:ws, :claim, :amount, :cur, :units, :day, :ref, :user)"""),
            {
                "ws": workspace,
                "claim": claim_id,
                "amount": amount,
                "cur": row["currency"],
                "units": body.units,
                "day": body.received_on,
                "ref": body.reference,
                "user": user["id"],
            },
        )
        realized = (
            await session.execute(
                text("""
            SELECT coalesce(sum(amount), 0) FROM mb.claim_credit
            WHERE claim_id = :c AND workspace_id = :ws"""),
                {"c": claim_id, "ws": workspace},
            )
        ).scalar_one()
        status = calc.claim_status(Decimal(row["claimed_amount"]), Decimal(realized), row["status"])
        await session.execute(
            text("""
            UPDATE mb.claim SET status = :s, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
            {"s": status, "id": claim_id, "ws": workspace},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user["id"],
            action="moneyback.credit_recorded",
            trace_id=request.state.trace_id,
            entity_type="claim",
            entity_id=str(claim_id),
            after={"amount": body.amount, "status": status},
        )
        return await _claim(session, workspace, claim_id, await _today(session, workspace))
