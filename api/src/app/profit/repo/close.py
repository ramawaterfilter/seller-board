"""Read model behind period close (REQ-174, CALC-024 / GV-025): the stores a close_hash covers
(the period's store, or every active store for a workspace-level row, whoever asks) and the
late postings with their lineage."""

from datetime import datetime
from uuid import UUID

from app.profit.repo.read import (
    FEE_DAY,
    LOCAL_DAY,
    ORDER_DAY,
    ORDER_LOCAL,
    REFUND_DAY,
    REFUND_LOCAL,
    RESTATED_DAY,
)
from sqlalchemy import text


def active_stores(conn, workspace: UUID, store: UUID | None = None) -> list[dict]:
    rows = conn.execute(
        text("""
        SELECT s.id, s.name, s.market, s.currency, s.timezone, s.tax_basis, s.channel,
               s.shipping_policy, s.legal_entity_id, le.name AS entity_name,
               c.kind AS channel_kind, false AS group_view
        FROM ws.store s
        LEFT JOIN ws.legal_entity le ON le.id = s.legal_entity_id
        JOIN ws.channel c ON c.code = s.channel
        WHERE s.workspace_id = :ws
          AND (s.id = CAST(:store AS uuid) OR (CAST(:store AS uuid) IS NULL AND s.active))
        ORDER BY s.id"""),
        {"ws": workspace, "store": store},
    ).mappings()
    return [dict(r) for r in rows]


def late_postings(conn, workspace: UUID, since: datetime, store: UUID | None = None) -> list[dict]:
    """Facts recorded after `since` (the earliest close) whose posted month differs from their
    own month: store, kind, posted_period_key, original_period_key, count. Restatements are the
    posted differences of orders restated after their month closed (ledger.order_restatement)."""
    fee_local = LOCAL_DAY.format(ts="f.posted_ts")
    rows = conn.execute(
        text(f"""
        SELECT x.store_id, st.name AS store_name, kind,
               to_char(posted, 'YYYY-MM') AS posted_period_key,
               to_char(local, 'YYYY-MM') AS original_period_key, count(*) AS n
        FROM (
          SELECT h.store_id, 'orders' AS kind, {ORDER_LOCAL} AS local, {ORDER_DAY} AS posted
          FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
          WHERE h.workspace_id = :ws AND h.created_at > :since
          UNION ALL
          SELECT h.store_id, 'restatements', {ORDER_LOCAL}, {RESTATED_DAY}
          FROM ledger.order_restatement d JOIN ledger.order_header h ON h.id = d.order_id
          JOIN ws.store s ON s.id = h.store_id
          WHERE d.workspace_id = :ws AND d.recorded_at > :since
          UNION ALL
          SELECT r.store_id, 'refunds', {REFUND_LOCAL}, {REFUND_DAY}
          FROM ledger.refund_event r JOIN ws.store s ON s.id = r.store_id
          LEFT JOIN ledger.order_header h ON h.id = r.order_id
          WHERE r.workspace_id = :ws AND r.recorded_at > :since
          UNION ALL
          SELECT f.store_id, 'fees', {fee_local}, {FEE_DAY}
          FROM ledger.fee_event f JOIN ws.store s ON s.id = f.store_id
          WHERE f.workspace_id = :ws AND f.recorded_at > :since) x
        JOIN ws.store st ON st.id = x.store_id
        WHERE to_char(posted, 'YYYY-MM') <> to_char(local, 'YYYY-MM')
          AND (CAST(:store AS uuid) IS NULL OR x.store_id = CAST(:store AS uuid))
        GROUP BY 1, 2, 3, 4, 5 ORDER BY 4, 5, 2, 3"""),
        {"ws": workspace, "since": since, "store": store},
    ).mappings()
    return [dict(r) for r in rows]
