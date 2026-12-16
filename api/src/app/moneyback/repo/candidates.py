"""mb.reimbursement_candidate SQL for the Money Back API (WP-16; SCR-070..073), plus the
workspace timezone "today" is computed in. Async functions take an AsyncSession."""

from sqlalchemy import text

CANDIDATE = (
    "c.id, c.candidate_type, c.counterparty, c.claimable, c.variant_id, v.variant_sku AS sku, "
    "p.title, c.order_external_id, c.reference, c.event_day, c.eligibility_deadline, c.qty, "
    "c.unit_cost, c.estimated_amount, c.currency, c.status, c.revision, s.name AS store, "
    "w.code AS warehouse"
)


async def workspace_timezone(session, workspace) -> str:
    return (
        await session.execute(
            text("SELECT timezone FROM ws.workspace WHERE id = :ws"), {"ws": workspace}
        )
    ).scalar_one()


async def list_candidates(session, workspace, types: list[str], status: str):
    return (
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
                {"ws": workspace, "types": types, "status": status},
            )
        )
        .mappings()
        .all()
    )


async def lock_status(session, workspace, candidate_id):
    return (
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


async def set_status(session, workspace, candidate_id, status: str) -> None:
    await session.execute(
        text("""
            UPDATE mb.reimbursement_candidate SET status = :s, revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
        {"s": status, "id": candidate_id, "ws": workspace},
    )


async def lock_for_claim(session, workspace, candidate_id):
    return (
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


async def mark_claimed(session, workspace, candidate_id) -> None:
    await session.execute(
        text("""
            UPDATE mb.reimbursement_candidate SET status = 'claimed', revision = revision + 1,
              updated_at = now() WHERE id = :id AND workspace_id = :ws"""),
        {"id": candidate_id, "ws": workspace},
    )
