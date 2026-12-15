"""Money Back candidate scan (WP-16). Finds what may be owed back from the own data:
- lost / damaged units per warehouse and product in the trailing 60-day window, from the
  stock reconciliation (CALC-040) and damaged counts, valued at unit COGS (CALC-071);
  own factories are internal write-offs (claimable = false), 3PL losses are claimable;
- refunds whose item has not come back within 45 days, up to 105 days (CALC-070);
- courier lines billed above 1.10 x the declared weight (CALC-069; CON-32 data only).
Candidates are upserted by a stable source key; once claimed or ignored a candidate is
frozen and later losses open a new one. Open candidates past their deadline expire.
Amazon FBA candidates (CON-01) need the Amazon connector and are not produced here.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.inventory.service import planner as inventory
from app.moneyback.domain import claims

LD_WINDOW_DAYS = 60
WEIGHT_TOLERANCE = Decimal("1.10")


def _decided(conn, workspace) -> dict:
    """Latest decision day per base key for candidates no longer open."""
    rows = conn.execute(
        text("""SELECT split_part(source_key, '@', 1) AS base, max(updated_at)::date AS day
                FROM mb.reimbursement_candidate WHERE workspace_id = :ws AND status <> 'open'
                GROUP BY 1"""),
        {"ws": workspace},
    ).all()
    return {base: day for base, day in rows}


def _unit_costs(conn, workspace, today) -> dict:
    rows = conn.execute(
        text("""SELECT DISTINCT ON (variant_id) variant_id, unit_cost, currency FROM cost.cost_batch
                WHERE workspace_id = :ws AND deleted_at IS NULL AND receipt_date <= :d
                ORDER BY variant_id, (store_id IS NOT NULL), receipt_date DESC"""),
        {"ws": workspace, "d": today},
    ).all()
    return {v: (Decimal(c), cur) for v, c, cur in rows}


def scan(conn, workspace, stores: list[dict], today: date) -> list[dict]:
    found: list[dict] = []
    decided = _decided(conn, workspace)
    costs = _unit_costs(conn, workspace, today)
    whs = inventory.visible_warehouses(conn, workspace, stores)
    since = today - timedelta(days=LD_WINDOW_DAYS - 1)
    damaged_now = defaultdict(int)
    for wh, v, d in conn.execute(
        text("""SELECT DISTINCT ON (warehouse_id, variant_id) warehouse_id, variant_id, damaged
                FROM inv.stock_snapshot WHERE workspace_id = :ws AND day <= :d
                ORDER BY warehouse_id, variant_id, day DESC"""),
        {"ws": workspace, "d": today},
    ).all():
        damaged_now[(wh, v)] = d
    for kind_type in ("lost", "damaged"):
        for wh in whs:
            for row in inventory.reconciliation(conn, workspace, [wh], since, today):
                base = f"{kind_type}:{wh['id']}:{row['variant_id']}"
                start = max(since, decided.get(base, since - timedelta(days=1)) + timedelta(days=1))
                if start != since:
                    row = next(
                        (
                            r
                            for r in inventory.reconciliation(conn, workspace, [wh], start, today)
                            if r["variant_id"] == row["variant_id"]
                        ),
                        row,
                    )
                variance = row["variance"] or 0
                lost = max(-variance, 0) if kind_type == "lost" else 0
                damaged = (
                    damaged_now[(wh["id"], row["variant_id"])] if kind_type == "damaged" else 0
                )
                cost, currency = costs.get(row["variant_id"], (None, None))
                res = claims.lost_damaged(
                    lost, damaged, max(variance, 0) if kind_type == "lost" else 0, 0, cost
                )
                if res["units"] <= 0:
                    continue
                found.append(
                    {
                        "type": kind_type,
                        "key": f"{base}@{start}",
                        "store": None,
                        "warehouse": wh["id"],
                        "counterparty": wh["name"],
                        "claimable": wh["kind"] != "factory",
                        "variant": row["variant_id"],
                        "order": None,
                        "reference": row["sku"],
                        "day": today,
                        "deadline": today + timedelta(days=LD_WINDOW_DAYS),
                        "qty": res["units"],
                        "unit_cost": cost,
                        "amount": res["value"],
                        "currency": currency,
                    }
                )
    store_ids = [s["id"] for s in stores]
    for r in conn.execute(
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
        {
            "ws": workspace,
            "stores": store_ids,
            "since": today - timedelta(days=105),
            "today": today,
        },
    ).mappings():
        candidate, amount, deadline = claims.refund_without_return(
            r["day"], today, False, r["reimbursed"], Decimal(r["amount"])
        )
        if candidate:
            found.append(
                {
                    "type": "refund_without_return",
                    "key": f"refund:{r['id']}",
                    "store": r["store_id"],
                    "warehouse": None,
                    "counterparty": "Customer return / carrier",
                    "claimable": True,
                    "variant": r["variant_id"],
                    "order": r["external_order_id"],
                    "reference": None,
                    "day": r["day"],
                    "deadline": deadline,
                    "qty": r["qty"],
                    "unit_cost": None,
                    "amount": amount,
                    "currency": r["currency"],
                }
            )
    for c in conn.execute(
        text("""SELECT id, store_id, provider_code, awb, order_ref, invoice_date, forward_charge,
                       charged_weight_g, declared_weight_g, currency FROM ing.courier_charge
                WHERE workspace_id = :ws AND store_id = ANY(:stores) AND declared_weight_g > 0
                  AND charged_weight_g > declared_weight_g * :tol AND match_status <> 'ignored'"""),
        {"ws": workspace, "stores": store_ids, "tol": WEIGHT_TOLERANCE},
    ).mappings():
        fee = Decimal(c["forward_charge"])
        ref = fee * c["declared_weight_g"] / c["charged_weight_g"]
        over = claims.fee_overcharge(fee, ref, 1, Decimal(0))
        if over > 0:
            found.append(
                {
                    "type": "fee_overcharge_weight",
                    "key": f"weight:{c['id']}",
                    "store": c["store_id"],
                    "warehouse": None,
                    "counterparty": c["provider_code"],
                    "claimable": True,
                    "variant": None,
                    "order": c["order_ref"],
                    "reference": c["awb"],
                    "day": c["invoice_date"],
                    "deadline": c["invoice_date"] + timedelta(days=60),
                    "qty": 1,
                    "unit_cost": None,
                    "amount": over,
                    "currency": c["currency"],
                }
            )
    return found


def persist(conn, workspace, found: list[dict], today: date) -> dict:
    for f in found:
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
            {**f, "ws": workspace},
        )
    expired = conn.execute(
        text("""UPDATE mb.reimbursement_candidate SET status = 'expired', updated_at = now(),
                  revision = revision + 1
                WHERE workspace_id = :ws AND status = 'open' AND eligibility_deadline < :d"""),
        {"ws": workspace, "d": today},
    ).rowcount
    return {"found": len(found), "expired": expired}
