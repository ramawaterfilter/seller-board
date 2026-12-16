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

from app.inventory.service import planner as inventory
from app.moneyback.domain import claims
from app.moneyback.repo import scan as repo
from app.platform.audit import append_audit
from app.profit.service import report

LD_WINDOW_DAYS = 60
WEIGHT_TOLERANCE = Decimal("1.10")


def _decided(conn, workspace) -> dict:
    """Latest decision day per base key for candidates no longer open."""
    return {base: day for base, day in repo.decided(conn, workspace)}


def _unit_costs(conn, workspace, today) -> dict:
    return {v: (Decimal(c), cur) for v, c, cur in repo.unit_costs(conn, workspace, today)}


def scan(conn, workspace, stores: list[dict], today: date) -> list[dict]:
    found: list[dict] = []
    decided = _decided(conn, workspace)
    costs = _unit_costs(conn, workspace, today)
    whs = inventory.visible_warehouses(conn, workspace, stores)
    since = today - timedelta(days=LD_WINDOW_DAYS - 1)
    damaged_now = defaultdict(int)
    for wh, v, d in repo.damaged(conn, workspace, today):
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
    for r in repo.refunds_pending(
        conn,
        {
            "ws": workspace,
            "stores": store_ids,
            "since": today - timedelta(days=105),
            "today": today,
        },
    ):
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
    for c in repo.weight_overcharges(
        conn,
        {"ws": workspace, "stores": store_ids, "tol": WEIGHT_TOLERANCE},
    ):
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
        repo.upsert_candidate(conn, {**f, "ws": workspace})
    expired = repo.expire(conn, workspace, today)
    return {"found": len(found), "expired": expired}


async def run(db, workspace, user_id, trace_id, f) -> dict:
    """Scan the stores in the caller's filter scope and upsert the candidates (audited)."""

    def build(conn):
        stores, _, today = report.context(
            conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
        )
        found = scan(conn, workspace, stores, today)
        return persist(conn, workspace, found, today)

    async with db.transaction(workspace) as session:
        result = await session.run_sync(build)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="moneyback.scanned",
            trace_id=trace_id,
            entity_type="workspace",
            entity_id=str(workspace),
            after=result,
        )
    return result
