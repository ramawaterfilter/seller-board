"""mb.claim and mb.claim_credit SQL (WP-16; CALC-044). Async functions take an AsyncSession.
Claims are manual records: nothing here calls a provider."""

from sqlalchemy import text


async def insert(session, params: dict):
    return (
        await session.execute(
            text("""
            INSERT INTO mb.claim (workspace_id, candidate_id, case_reference, policy_version,
              evidence_note, deadline, filed_on, filed_by, claimed_amount, currency)
            VALUES (:ws, :c, :ref, :policy, :evidence, :deadline, :today, :user, :amount, :cur)
            RETURNING id"""),
            params,
        )
    ).scalar_one()


async def get(session, workspace, claim_id):
    return (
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


async def credits(session, workspace, claim_id):
    return (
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


async def ids(session, workspace):
    return (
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


async def lock(session, workspace, claim_id):
    return (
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


async def update(session, workspace, claim_id, changes: dict) -> None:
    """`changes` keys are ClaimPatch field names (never user text), bound as parameters."""
    sets = ", ".join(f"{k} = :{k}" for k in changes)
    await session.execute(
        text(f"""
            UPDATE mb.claim SET {sets}, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
        {**changes, "id": claim_id, "ws": workspace},
    )


async def insert_credit(session, params: dict) -> None:
    await session.execute(
        text("""
            INSERT INTO mb.claim_credit (workspace_id, claim_id, amount, currency, units,
              received_on, reference, created_by)
            VALUES (:ws, :claim, :amount, :cur, :units, :day, :ref, :user)"""),
        params,
    )


async def realized(session, workspace, claim_id):
    return (
        await session.execute(
            text("""
            SELECT coalesce(sum(amount), 0) FROM mb.claim_credit
            WHERE claim_id = :c AND workspace_id = :ws"""),
            {"c": claim_id, "ws": workspace},
        )
    ).scalar_one()


async def set_status(session, workspace, claim_id, status: str) -> None:
    await session.execute(
        text("""
            UPDATE mb.claim SET status = :s, revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
        {"s": status, "id": claim_id, "ws": workspace},
    )
