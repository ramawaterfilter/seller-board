"""Money Back candidates (WP-16; SCR-070..072): list, ignore / reopen, and file a claim on one.
Filing is a manual record: nothing is sent to a 3PL, courier or marketplace. Every write
appends platform.audit_log in the same transaction."""

from datetime import date
from decimal import Decimal

from app.errors import AppError
from app.moneyback.repo import candidates as repo
from app.moneyback.repo import claims as claim_repo
from app.moneyback.service import claims
from app.moneyback.service.common import money, today
from app.platform.audit import append_audit

TYPES = {
    "lost-damaged": ("lost", "damaged"),
    "returns": ("return_not_received", "refund_without_return"),
    "fee-changes": ("fee_overcharge_weight", "fee_overcharge_dimension"),
}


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


async def list_candidates(db, workspace, group: str, status: str) -> dict:
    types = sum(TYPES.values(), ()) if group == "all" else TYPES[group]
    async with db.transaction(workspace) as session:
        day = await today(session, workspace)
        rows = await repo.list_candidates(session, workspace, list(types), status)
    items = [candidate_out(r, day) for r in rows]
    totals: dict = {}
    for r in rows:
        if r["estimated_amount"] is not None and r["claimable"]:
            totals[r["currency"]] = totals.get(r["currency"], Decimal(0)) + r["estimated_amount"]
    return {
        "as_of": day,
        "items": items,
        "claimable_totals": [money(v, k) for k, v in sorted(totals.items())],
    }


async def set_status(db, workspace, user_id, trace_id, candidate_id, revision, status) -> dict:
    async with db.transaction(workspace) as session:
        row = await repo.lock_status(session, workspace, candidate_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Candidate was not found.")
        if row["revision"] != revision:
            raise AppError(
                409, "REVISION_CONFLICT", "Candidate changed. Refresh before trying again."
            )
        if row["status"] not in ("open", "ignored"):
            raise AppError(422, "CANDIDATE_LOCKED", "Claimed or expired candidates cannot change.")
        await repo.set_status(session, workspace, candidate_id, status)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="moneyback.candidate_" + status,
            trace_id=trace_id,
            entity_type="reimbursement_candidate",
            entity_id=str(candidate_id),
            before={"status": row["status"]},
            after={"status": status},
        )
    return {"id": candidate_id, "status": status, "revision": row["revision"] + 1}


async def file_claim(db, workspace, user_id, trace_id, candidate_id, body: dict) -> dict:
    """A manual filing record (no provider call): the candidate becomes 'claimed'."""
    async with db.transaction(workspace) as session:
        cand = await repo.lock_for_claim(session, workspace, candidate_id)
        if cand is None:
            raise AppError(404, "NOT_FOUND", "Candidate was not found.")
        if cand["revision"] != body["revision"]:
            raise AppError(
                409, "REVISION_CONFLICT", "Candidate changed. Refresh before trying again."
            )
        if cand["status"] != "open" or not cand["claimable"] or cand["currency"] is None:
            raise AppError(
                422, "NOT_CLAIMABLE", "Only open, claimable, valued candidates can be claimed."
            )
        day = await today(session, workspace)
        claim = await claim_repo.insert(
            session,
            {
                "ws": workspace,
                "c": candidate_id,
                "ref": body["case_reference"],
                "policy": body["policy_version"],
                "evidence": body["evidence_note"],
                "deadline": body["deadline"] or cand["eligibility_deadline"],
                "today": day,
                "user": user_id,
                "amount": Decimal(body["claimed_amount"]),
                "cur": cand["currency"],
            },
        )
        await repo.mark_claimed(session, workspace, candidate_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="moneyback.claim_filed",
            trace_id=trace_id,
            entity_type="claim",
            entity_id=str(claim),
            after={"candidate": str(candidate_id), "amount": body["claimed_amount"]},
        )
        return await claims.view(session, workspace, claim, day)
