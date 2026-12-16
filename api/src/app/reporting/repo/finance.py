"""Finance rows (WP-25; SCR-112 cashflow, SCR-113 accounting export): rep.cash_entry,
rep.gl_account_map, and the purchase-order goods outflow read from inv.purchase_order.
Sync functions take a run_sync connection; async ones an AsyncSession."""

from sqlalchemy import text


def recent_entries(conn, workspace):
    return (
        conn.execute(
            text("""
            SELECT id, day, kind, amount, currency, note, revision FROM rep.cash_entry
            WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY day DESC LIMIT 200"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )


def entries_until(conn, workspace, end):
    """(day, kind, amount, currency) of live entries up to `end`, oldest first."""
    return conn.execute(
        text("""
        SELECT day, kind, amount, currency FROM rep.cash_entry
        WHERE workspace_id = :ws AND deleted_at IS NULL AND day <= :b ORDER BY day"""),
        {"ws": workspace, "b": end},
    ).all()


def purchase_order_values(conn, workspace, start, end):
    """(ordered_on, currency, freight + line value) of placed purchase orders in the period."""
    return conn.execute(
        text("""
        SELECT o.ordered_on, o.currency,
               o.freight + coalesce((SELECT sum(l.qty * l.unit_price) FROM inv.purchase_order_line l
                                     WHERE l.purchase_order_id = o.id), 0)
        FROM inv.purchase_order o WHERE o.workspace_id = :ws AND o.ordered_on BETWEEN :a AND :b
          AND o.status NOT IN ('draft', 'cancelled')"""),
        {"ws": workspace, "a": start, "b": end},
    ).all()


async def insert_entry(session, params: dict):
    """params: ws, day, kind, amount, cur, note, user."""
    return (
        (
            await session.execute(
                text("""
            INSERT INTO rep.cash_entry (workspace_id, day, kind, amount, currency, note, created_by)
            VALUES (:ws, :day, :kind, :amount, :cur, :note, :user)
            RETURNING id, day, kind, amount, currency, note, revision"""),
                params,
            )
        )
        .mappings()
        .one()
    )


async def soft_delete_entry(session, workspace, entry_id, revision) -> int:
    return (
        await session.execute(
            text("""
            UPDATE rep.cash_entry SET deleted_at = now(), revision = revision + 1
            WHERE id = :id AND workspace_id = :ws AND revision = :rev AND deleted_at IS NULL"""),
            {"id": entry_id, "ws": workspace, "rev": revision},
        )
    ).rowcount


async def account_map(session, workspace) -> dict:
    return dict(
        (
            await session.execute(
                text("""
            SELECT pnl_line, account FROM rep.gl_account_map WHERE workspace_id = :ws"""),
                {"ws": workspace},
            )
        ).all()
    )


def account_map_sync(conn, workspace) -> dict:
    return dict(
        conn.execute(
            text("SELECT pnl_line, account FROM rep.gl_account_map WHERE workspace_id = :ws"),
            {"ws": workspace},
        ).all()
    )


async def upsert_account(session, workspace, line, account, user_id) -> None:
    await session.execute(
        text("""
                INSERT INTO rep.gl_account_map (workspace_id, pnl_line, account, updated_by)
                VALUES (:ws, :line, :acc, :user)
                ON CONFLICT (workspace_id, pnl_line) DO UPDATE SET account = EXCLUDED.account,
                  updated_by = EXCLUDED.updated_by, updated_at = now(),
                  revision = rep.gl_account_map.revision + 1"""),
        {"ws": workspace, "line": line, "acc": account, "user": user_id},
    )
