"""Money Back claims (WP-16; SCR-073; CALC-044 realization, CALC-068 reimbursement gap).
Credits are tracked per claim and are not booked into the P&L (they arrive in the ledger
through settlements). Every write appends platform.audit_log in the same transaction."""

from datetime import date
from decimal import Decimal

from app.errors import AppError
from app.moneyback.domain import claims as calc
from app.moneyback.repo import claims as repo
from app.moneyback.service.common import Q4, money, today
from app.platform.audit import append_audit


async def view(session, workspace, claim_id, today: date) -> dict:
    row = await repo.get(session, workspace, claim_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Claim was not found.")
    credits = await repo.credits(session, workspace, claim_id)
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


async def list_claims(db, workspace) -> dict:
    async with db.transaction(workspace) as session:
        day = await today(session, workspace)
        ids = await repo.ids(session, workspace)
        items = [await view(session, workspace, i, day) for i in ids]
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
    return {"as_of": day, "items": items, "totals": totals}


async def _lock(session, workspace, claim_id, revision):
    row = await repo.lock(session, workspace, claim_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Claim was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Claim changed. Refresh before trying again.")
    return row


async def update(db, workspace, user_id, trace_id, claim_id, revision, changes: dict) -> dict:
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with db.transaction(workspace) as session:
        row = await _lock(session, workspace, claim_id, revision)
        if changes.get("status") == "appealed" and row["status"] != "rejected":
            raise AppError(422, "CLAIM_TRANSITION", "Only a rejected claim can be appealed.")
        if row["status"] in ("realized", "withdrawn") and "status" in changes:
            raise AppError(
                422, "CLAIM_TRANSITION", "Realized or withdrawn claims cannot change status."
            )
        await repo.update(session, workspace, claim_id, changes)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="moneyback.claim_updated",
            trace_id=trace_id,
            entity_type="claim",
            entity_id=str(claim_id),
            before={"status": row["status"]},
            after=changes,
        )
        return await view(session, workspace, claim_id, await today(session, workspace))


async def add_credit(db, workspace, user_id, trace_id, claim_id, body: dict) -> dict:
    """Record a reimbursement received (CALC-044): the claim becomes partial or realized."""
    amount = Decimal(body["amount"])
    if amount <= 0:
        raise AppError(400, "VALIDATION_ERROR", "A credit must be above zero.")
    async with db.transaction(workspace) as session:
        row = await _lock(session, workspace, claim_id, body["revision"])
        if row["status"] in ("withdrawn",):
            raise AppError(422, "CLAIM_TRANSITION", "Withdrawn claims take no credits.")
        await repo.insert_credit(
            session,
            {
                "ws": workspace,
                "claim": claim_id,
                "amount": amount,
                "cur": row["currency"],
                "units": body["units"],
                "day": body["received_on"],
                "ref": body["reference"],
                "user": user_id,
            },
        )
        realized = await repo.realized(session, workspace, claim_id)
        status = calc.claim_status(Decimal(row["claimed_amount"]), Decimal(realized), row["status"])
        await repo.set_status(session, workspace, claim_id, status)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="moneyback.credit_recorded",
            trace_id=trace_id,
            entity_type="claim",
            entity_id=str(claim_id),
            after={"amount": body["amount"], "status": status},
        )
        return await view(session, workspace, claim_id, await today(session, workspace))
