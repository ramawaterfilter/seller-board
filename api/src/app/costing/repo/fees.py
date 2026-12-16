"""ledger.fee_taxonomy classification and its fee-event totals (WP-07, SCR-032)."""

from sqlalchemy import text


async def taxonomy_with_totals(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT t.id, t.channel, t.fee_code, t.pnl_line, t.revision, t.first_seen_at,
                   t.classified_at, f.currency, count(f.id) AS events, sum(f.amount) AS amount,
                   max(f.posted_ts) AS last_posted
            FROM ledger.fee_taxonomy t
            LEFT JOIN ledger.fee_event f ON f.taxonomy_id = t.id AND f.workspace_id = t.workspace_id
            WHERE t.workspace_id = :ws
            GROUP BY t.id, f.currency ORDER BY t.pnl_line = 'unclassified' DESC, t.fee_code"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def lock(session, workspace, taxonomy_id):
    return (
        (
            await session.execute(
                text("""
            SELECT id, fee_code, pnl_line, revision FROM ledger.fee_taxonomy
            WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                {"id": taxonomy_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def classify(session, workspace, taxonomy_id, pnl_line: str, actor):
    return (
        (
            await session.execute(
                text("""
            UPDATE ledger.fee_taxonomy SET pnl_line = :line, classified_at = now(),
              classified_by = :user, revision = revision + 1
            WHERE id = :id AND workspace_id = :ws
            RETURNING id, channel, fee_code, pnl_line, revision, classified_at"""),
                {"line": pnl_line, "user": actor, "id": taxonomy_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )
