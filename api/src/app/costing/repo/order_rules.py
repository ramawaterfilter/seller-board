"""cost.order_inclusion_rule rows and the order values a rule could match (WP-35; CALC-104).
Lock, update and soft delete go through repo.common with TABLE / COLUMNS."""

from sqlalchemy import text

TABLE = "cost.order_inclusion_rule"
COLUMNS = "id, store_id, rule_type, value, retain_costs, treat_as_rto, revision, updated_at"


async def list_rules(session, workspace):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {COLUMNS} FROM cost.order_inclusion_rule
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY rule_type, value"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def observed(session, workspace):
    """What a rule could match: observed statuses, channels and tags (last 365 days)."""
    return (
        (
            await session.execute(
                text("""
            SELECT array_agg(DISTINCT status) AS statuses,
                   array_agg(DISTINCT coalesce(sales_channel_detail, channel)) AS channels,
                   (SELECT array_agg(DISTINCT t) FROM ledger.order_header o, unnest(o.tags) t
                    WHERE o.workspace_id = :ws AND o.order_ts > now() - interval '365 days') AS tags
            FROM ledger.order_header
            WHERE workspace_id = :ws AND order_ts > now() - interval '365 days'"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .one()
    )


async def duplicate(session, params: dict) -> bool:
    """params: ws, rule_type, value, store_id (extra keys are ignored by the driver)."""
    return (
        await session.execute(
            text("""
            SELECT EXISTS (SELECT 1 FROM cost.order_inclusion_rule
              WHERE workspace_id = :ws AND deleted_at IS NULL AND rule_type = :rule_type
                AND value = :value AND store_id IS NOT DISTINCT FROM :store_id)"""),
            params,
        )
    ).scalar_one()


async def insert(session, params: dict):
    """params: ws, user, store_id, rule_type, value, retain_costs, treat_as_rto."""
    return (
        (
            await session.execute(
                text(f"""
            INSERT INTO cost.order_inclusion_rule
              (workspace_id, created_by, store_id, rule_type, value, retain_costs, treat_as_rto)
            VALUES (:ws, :user, :store_id, :rule_type, :value, :retain_costs, :treat_as_rto)
            RETURNING {COLUMNS}"""),
                params,
            )
        )
        .mappings()
        .one()
    )


def ensure_status_rule(conn, workspace, user, value: str) -> None:
    """Sync (run_sync): idempotent workspace-wide status inclusion rule (CALC-090), e.g.
    'undone' for marketplace-upload undos."""
    conn.execute(
        text("""
            INSERT INTO cost.order_inclusion_rule
              (workspace_id, created_by, store_id, rule_type, value, retain_costs, treat_as_rto)
            VALUES (:ws, :user, NULL, 'status', :value, false, false)
            ON CONFLICT (workspace_id,
              coalesce(store_id, '00000000-0000-0000-0000-000000000000'::uuid), rule_type, value)
              WHERE deleted_at IS NULL DO NOTHING"""),
        {"ws": workspace, "user": user, "value": value},
    )
