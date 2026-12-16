"""SQL of the Money Back candidate scan (WP-16; CALC-040, CALC-069..071): decided keys, unit
costs, damaged stock, refunds still waiting for their item, courier weight overcharges, and
the candidate upsert / expiry. Sync functions take a run_sync connection."""

from datetime import date

from sqlalchemy import text


def decided(conn, workspace) -> list:
    return conn.execute(
        text("""SELECT split_part(source_key, '@', 1) AS base, max(updated_at)::date AS day
                FROM mb.reimbursement_candidate WHERE workspace_id = :ws AND status <> 'open'
                GROUP BY 1"""),
        {"ws": workspace},
    ).all()


def unit_costs(conn, workspace, today: date) -> list:
    return conn.execute(
        text("""SELECT DISTINCT ON (variant_id) variant_id, unit_cost, currency FROM cost.cost_batch
                WHERE workspace_id = :ws AND deleted_at IS NULL AND receipt_date <= :d
                ORDER BY variant_id, (store_id IS NOT NULL), receipt_date DESC, created_at DESC,
                         id DESC"""),
        {"ws": workspace, "d": today},
    ).all()


def damaged(conn, workspace, today: date) -> list:
    return conn.execute(
        text("""SELECT DISTINCT ON (warehouse_id, variant_id) warehouse_id, variant_id, damaged
                FROM inv.stock_snapshot WHERE workspace_id = :ws AND day <= :d
                ORDER BY warehouse_id, variant_id, day DESC"""),
        {"ws": workspace, "d": today},
    ).all()


def refunds_pending(conn, params: dict):
    return conn.execute(
        text("""SELECT r.id, r.store_id, h.external_order_id, l.variant_id, r.qty,
                       (r.posted_ts AT TIME ZONE s.timezone)::date AS day,
                       r.refunded_amount + r.refunded_tax AS amount, r.currency,
                       EXISTS (SELECT 1 FROM mb.reimbursement_candidate c
                               WHERE c.workspace_id = r.workspace_id
                                 AND c.source_key = 'refund:' || r.id
                                 AND c.status IN ('claimed', 'auto_reimbursed')) AS reimbursed
                FROM ledger.refund_event r JOIN ws.store s ON s.id = r.store_id
                LEFT JOIN ledger.order_header h ON h.id = r.order_id
                LEFT JOIN ledger.order_line l ON l.id = r.order_line_id
                WHERE r.workspace_id = :ws AND r.store_id = ANY(:stores) AND r.qty > 0
                  AND coalesce(r.return_condition, 'UNKNOWN') IN ('PENDING', 'UNKNOWN')
                  AND (r.posted_ts AT TIME ZONE s.timezone)::date BETWEEN :since AND :today"""),
        params,
    ).mappings()


def weight_overcharges(conn, params: dict):
    return conn.execute(
        text("""SELECT id, store_id, provider_code, awb, order_ref, invoice_date, forward_charge,
                       charged_weight_g, declared_weight_g, currency FROM ing.courier_charge
                WHERE workspace_id = :ws AND store_id = ANY(:stores) AND declared_weight_g > 0
                  AND charged_weight_g > declared_weight_g * :tol AND match_status <> 'ignored'"""),
        params,
    ).mappings()


def upsert_candidate(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO mb.reimbursement_candidate (workspace_id, store_id, warehouse_id,
              candidate_type, source_key, counterparty, claimable, variant_id, order_external_id,
              reference, event_day, eligibility_deadline, qty, unit_cost, estimated_amount,
              currency)
            VALUES (:ws, :store, :warehouse, :type, :key, :counterparty, :claimable, :variant,
              :order, :reference, :day, :deadline, :qty, :unit_cost, :amount, :currency)
            ON CONFLICT (workspace_id, source_key) DO UPDATE SET
              qty = EXCLUDED.qty, estimated_amount = EXCLUDED.estimated_amount,
              unit_cost = EXCLUDED.unit_cost, eligibility_deadline = EXCLUDED.eligibility_deadline,
              updated_at = now(), revision = mb.reimbursement_candidate.revision + 1
            WHERE mb.reimbursement_candidate.status = 'open'
              AND (mb.reimbursement_candidate.qty, mb.reimbursement_candidate.estimated_amount)
                  IS DISTINCT FROM (EXCLUDED.qty, EXCLUDED.estimated_amount)"""),
        params,
    )


def expire(conn, workspace, today: date) -> int:
    return conn.execute(
        text("""UPDATE mb.reimbursement_candidate SET status = 'expired', updated_at = now(),
                  revision = revision + 1
                WHERE workspace_id = :ws AND status = 'open' AND eligibility_deadline < :d"""),
        {"ws": workspace, "d": today},
    ).rowcount
