"""Alert checks (WP-17). Each enabled rule turns current data into findings; CALC-043 dedup
decides what is raised; open alerts whose condition has cleared are resolved automatically.
In-app delivery is immediate; e-mail is recorded as not configured until a sender exists.
ponytail: runs on request (POST /alerts/run); a scheduled run arrives with the worker (M9).
"""

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.alerts.domain import engine
from app.inventory.service import planner as inventory
from app.profit.service import report


def rules(conn, workspace) -> dict:
    """Stored rules merged over the defaults (a missing row means the default, enabled)."""
    stored = {
        r["rule_type"]: dict(r)
        for r in conn.execute(
            text("SELECT * FROM alert.alert_rule WHERE workspace_id = :ws"), {"ws": workspace}
        ).mappings()
    }
    out = {}
    for rule_type, (category, priority, params, label) in engine.RULES.items():
        row = stored.get(rule_type) or {
            "id": None,
            "rule_type": rule_type,
            "category": category,
            "priority": priority,
            "params": params,
            "dedup_ttl_hours": 24,
            "escalate_after_hours": 24,
            "channels": ["in_app"],
            "recipients": [],
            "excluded_products": [],
            "excluded_stores": [],
            "enabled": True,
            "revision": None,
        }
        out[rule_type] = {**row, "params": {**params, **(row["params"] or {})}, "label": label}
    return out


def _finding(rule_type, entity, description, store=None, variant=None, condition=""):
    return {
        "rule_type": rule_type,
        "entity": entity,
        "description": description,
        "store": store,
        "variant": variant,
        "hash": engine.dedup_hash(rule_type, entity, condition),
    }


def findings(conn, workspace, stores: list[dict], currency: str, today: date, active: dict):
    out: list[dict] = []
    ids = [s["id"] for s in stores]
    if {"OOS_SOON", "REORDER_DUE"} & set(active):
        rows, _ = inventory.planner(conn, workspace, stores, currency, today)
        for r in rows:
            entity = {"warehouse": str(r["warehouse_id"]), "variant": str(r["variant_id"])}
            where = f"{r['sku']} in {r['warehouse']}"
            if (
                "OOS_SOON" in active
                and r["velocity"]
                and (
                    r["available"] == 0
                    or (r["days_of_cover"] is not None and r["days_of_cover"] < r["lead_days"])
                )
            ):
                text_ = (
                    f"{where} is out of stock"
                    if r["available"] == 0
                    else f"{where} covers {r['days_of_cover']:.0f} days"
                    f" (lead time {r['lead_days']} days)"
                )
                out.append(_finding("OOS_SOON", entity, text_, variant=r["variant_id"]))
            if "REORDER_DUE" in active and r["status"] == "REORDER_NOW":
                out.append(
                    _finding(
                        "REORDER_DUE",
                        entity,
                        f"Reorder {r['reorder_qty']} units of {where}",
                        variant=r["variant_id"],
                    )
                )
    if "SHIPMENT_DEVIATION" in active:
        grace = int(active["SHIPMENT_DEVIATION"]["params"].get("grace_days", 3))
        for po in conn.execute(
            text("""
            SELECT id, number, expected_on FROM inv.purchase_order WHERE workspace_id = :ws
              AND status IN ('ordered', 'shipped') AND expected_on < :d"""),
            {"ws": workspace, "d": today - timedelta(days=grace)},
        ).mappings():
            out.append(
                _finding(
                    "SHIPMENT_DEVIATION",
                    {"po": str(po["id"])},
                    f"{po['number']} was expected on {po['expected_on']}",
                )
            )
    if ids and {"COGS_MISSING", "UNCLASSIFIED_FEE"} & set(active):
        days = int(
            active.get("COGS_MISSING", active.get("UNCLASSIFIED_FEE"))["params"].get("days", 7)
        )
        book = report.build_book(
            conn, workspace, stores, today - timedelta(days=days - 1), today, currency
        )
        if "COGS_MISSING" in active:
            for row in report.products(book, "sku"):
                if row["key"] not in ("unallocated", "unmapped") and row["components"].cogs is None:
                    out.append(
                        _finding(
                            "COGS_MISSING",
                            {"variant": row["key"]},
                            f"{row['label']} sold in the last {days} days without COGS",
                            variant=row["key"],
                        )
                    )
        if "UNCLASSIFIED_FEE" in active:
            by_store: dict = defaultdict(Decimal)
            for cell in book.cells:
                if cell.c.unclassified_fees:
                    by_store[(cell.store["id"], cell.store["name"])] += cell.c.unclassified_fees
            for (sid, name), amount in by_store.items():
                out.append(
                    _finding(
                        "UNCLASSIFIED_FEE",
                        {"store": str(sid)},
                        f"{name}: {abs(amount):.2f} {currency} of unclassified fees",
                        store=sid,
                    )
                )
    if ids and {"AD_SPEND_MISSING", "AD_SPEND_SPIKE"} & set(active):
        spend: dict = defaultdict(dict)
        for acc, store, day, amount in conn.execute(
            text("""
            SELECT ad_account_id, store_id, day, sum(spend) FROM ads.ad_spend_day
            WHERE workspace_id = :ws AND store_id = ANY(:stores) AND day BETWEEN :a AND :b
            GROUP BY 1, 2, 3"""),
            {
                "ws": workspace,
                "stores": ids,
                "a": today - timedelta(days=15),
                "b": today - timedelta(days=1),
            },
        ).all():
            spend[(acc, store)][day] = Decimal(amount)
        yesterday = today - timedelta(days=1)
        for (acc, store), days in spend.items():
            prior = [v for d, v in days.items() if d < yesterday]
            if "AD_SPEND_MISSING" in active and prior and yesterday not in days:
                out.append(
                    _finding(
                        "AD_SPEND_MISSING",
                        {"account": str(acc)},
                        "An ad account reported spend recently but none yesterday",
                        store=store,
                    )
                )
            mult = Decimal(
                active.get("AD_SPEND_SPIKE", {"params": {}})["params"].get("multiple", "2")
            )
            if "AD_SPEND_SPIKE" in active and prior and yesterday in days:
                mean = sum(prior, Decimal(0)) / len(prior)
                if mean > 0 and days[yesterday] > mult * mean:
                    out.append(
                        _finding(
                            "AD_SPEND_SPIKE",
                            {"account": str(acc)},
                            f"Yesterday's spend is {days[yesterday] / mean:.1f}x the recent mean",
                            store=store,
                            condition=str(yesterday),
                        )
                    )
    if "SOURCE_STALE" in active:
        hours = int(active["SOURCE_STALE"]["params"].get("hours", 48))
        for sid, name, last in conn.execute(
            text("""
            SELECT s.id, s.name, max(h.order_ts) FROM ws.store s
            JOIN ledger.order_header h ON h.store_id = s.id
            WHERE s.workspace_id = :ws AND s.id = ANY(:stores) GROUP BY 1, 2"""),
            {"ws": workspace, "stores": ids},
        ).all():
            if datetime.now(last.tzinfo) - last > timedelta(hours=hours):
                out.append(
                    _finding(
                        "SOURCE_STALE",
                        {"store": str(sid)},
                        f"{name}: no new orders since {last:%Y-%m-%d %H:%M} UTC",
                        store=sid,
                    )
                )
    if "COURIER_UNMATCHED" in active:
        days = int(active["COURIER_UNMATCHED"]["params"].get("days", 30))
        n = conn.execute(
            text("""
            SELECT count(*) FROM ing.courier_charge WHERE workspace_id = :ws
              AND match_status IN ('unmatched', 'ambiguous') AND invoice_date < :d"""),
            {"ws": workspace, "d": today - timedelta(days=days)},
        ).scalar_one()
        if n:
            out.append(
                _finding(
                    "COURIER_UNMATCHED",
                    {"workspace": "all"},
                    f"{n} courier charges unmatched for more than {days} days",
                )
            )
    return out


def run(conn, workspace, stores, currency, today, now: datetime) -> dict:
    """Raise new alerts (dedup within each rule's TTL) and resolve cleared ones."""
    all_rules = rules(conn, workspace)
    active = {k: r for k, r in all_rules.items() if r["enabled"]}
    found = findings(conn, workspace, stores, currency, today, active)
    found = [
        f
        for f in found
        if str(f.get("variant") or "")
        not in {str(x) for x in active[f["rule_type"]]["excluded_products"]}
        and str(f.get("store") or "")
        not in {str(x) for x in active[f["rule_type"]]["excluded_stores"]}
    ]
    recent = {
        h: ts
        for h, ts in conn.execute(
            text("""
            SELECT dedup_hash, max(raised_at) FROM alert.alert WHERE workspace_id = :ws
              AND (resolved_at IS NULL OR raised_at > :since) GROUP BY 1"""),
            {"ws": workspace, "since": now - timedelta(hours=720)},
        ).all()
    }
    raised = 0
    for rule_type, rule in active.items():
        batch = [dict(f, ts=now) for f in found if f["rule_type"] == rule_type]
        prev = {h: ts for h, ts in recent.items() if any(f["hash"] == h for f in batch)}
        for f in engine.dedup(batch, prev, rule["dedup_ttl_hours"]):
            delivered = {"in_app": now.isoformat()}
            if "email" in rule["channels"]:
                delivered["email"] = "not_configured"
            raised += conn.execute(
                text("""
                INSERT INTO alert.alert (workspace_id, rule_id, rule_type, priority, store_id,
                  variant_id, entity_ref, dedup_hash, description, raised_at, delivered)
                VALUES (:ws, :rule, :type, :priority, :store, :variant, CAST(:entity AS jsonb),
                  :hash, :description, :now, CAST(:delivered AS jsonb))
                ON CONFLICT (workspace_id, dedup_hash) WHERE resolved_at IS NULL DO NOTHING"""),
                {
                    "ws": workspace,
                    "rule": rule["id"],
                    "type": rule_type,
                    "priority": rule["priority"],
                    "store": f.get("store"),
                    "variant": f.get("variant"),
                    "entity": json.dumps(f["entity"]),
                    "hash": f["hash"],
                    "description": f["description"],
                    "now": now,
                    "delivered": json.dumps(delivered),
                },
            ).rowcount
    current = [f["hash"] for f in found]
    cleared = conn.execute(
        text("""
        UPDATE alert.alert SET resolved_at = :now, comment = coalesce(comment, 'Condition cleared'),
          revision = revision + 1
        WHERE workspace_id = :ws AND resolved_at IS NULL AND rule_type = ANY(:types)
          AND NOT (dedup_hash = ANY(:current))"""),
        {"ws": workspace, "now": now, "types": list(active), "current": current},
    ).rowcount
    return {"findings": len(found), "raised": raised, "cleared": cleared}
