"""Alert checks (WP-17). Each enabled rule turns current data into findings; CALC-043 dedup
decides what is raised; open alerts whose condition has cleared are resolved automatically.
In-app delivery is immediate; e-mail is recorded as not configured until a sender exists.
ponytail: runs on request (POST /alerts/run); a scheduled run arrives with the worker (M9).
"""

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.alerts.domain import engine
from app.alerts.repo import alerts as alerts_repo
from app.alerts.repo import rules as rules_repo
from app.alerts.repo import signals
from app.inventory.service import planner as inventory
from app.profit.service import report
from app.workspace.service import periods

ZERO = Decimal(0)


def rules(conn, workspace) -> dict:
    """Stored rules merged over the defaults (a missing row means the default, enabled)."""
    stored = {r["rule_type"]: dict(r) for r in rules_repo.stored(conn, workspace)}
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
        for po in signals.late_purchase_orders(conn, workspace, today - timedelta(days=grace)):
            out.append(
                _finding(
                    "SHIPMENT_DEVIATION",
                    {"po": str(po["id"])},
                    f"{po['number']} was expected on {po['expected_on']}",
                )
            )
    if ids and {"COGS_MISSING", "UNCLASSIFIED_FEE"} & set(active):
        books: dict[int, object] = {}  # each rule looks back its own `days`

        def book_for(rule_type: str):
            days = int(active[rule_type]["params"].get("days", 7))
            if days not in books:
                books[days] = report.build_book(
                    conn, workspace, stores, today - timedelta(days=days - 1), today, currency
                )
            return books[days], days

        if "COGS_MISSING" in active:
            book, days = book_for("COGS_MISSING")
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
            book, days = book_for("UNCLASSIFIED_FEE")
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
        back = max(15, _missing_days(active) + 1)
        rows = signals.daily_ad_spend(
            conn, workspace, ids, today - timedelta(days=back), today - timedelta(days=1)
        )
        out += ad_spend_findings(rows, today, active)
    if "SOURCE_STALE" in active:
        hours = int(active["SOURCE_STALE"]["params"].get("hours", 48))
        for sid, name, last in signals.last_order_per_store(conn, workspace, ids):
            if datetime.now(last.tzinfo) - last > timedelta(hours=hours):
                out.append(
                    _finding(
                        "SOURCE_STALE",
                        {"store": str(sid)},
                        f"{name}: no new orders since {last:%Y-%m-%d %H:%M} UTC",
                        store=sid,
                    )
                )
    if "SYNC_DEAD" in active:
        for cid, shop, last_error, at in signals.dead_syncs(conn, workspace):
            out.append(
                _finding(
                    "SYNC_DEAD",
                    {"connector": str(cid)},
                    f"{shop}: sync stopped after its automatic retries"
                    f" (last error {last_error or 'unknown'}); see runbook RB-02",
                    condition=str(at),
                )
            )
    if "CLOSED_PERIOD_DRIFT" in active:
        for d in periods.drifted(conn, workspace):
            out.append(
                _finding(
                    "CLOSED_PERIOD_DRIFT",
                    {"period": d["period_key"]},
                    f"Closed period {d['period_key']} no longer matches its close hash;"
                    " reopen it or reverse the change (RB-11)",
                    condition=d["current_hash"],
                )
            )
    if "COURIER_UNMATCHED" in active:
        days = int(active["COURIER_UNMATCHED"]["params"].get("days", 30))
        n = signals.unmatched_courier_before(conn, workspace, today - timedelta(days=days))
        if n:
            out.append(
                _finding(
                    "COURIER_UNMATCHED",
                    {"workspace": "all"},
                    f"{n} courier charges unmatched for more than {days} days",
                )
            )
    return out


def _missing_days(active: dict) -> int:
    return int(active.get("AD_SPEND_MISSING", {"params": {}})["params"].get("days", 7))


def ad_spend_findings(rows, today: date, active: dict) -> list[dict]:
    """Spend-only ad alerts from (account, store, day, spend) rows up to yesterday.
    AD_SPEND_MISSING: an account with spend in the rule's `days` before yesterday and none
    yesterday - no row, or a cleared month's 0 row, both count as none. AD_SPEND_SPIKE:
    yesterday above `multiple` x the mean of the earlier days with spend."""
    spend: dict = defaultdict(dict)
    for acc, store, day, amount in rows:
        spend[(acc, store)][day] = Decimal(amount)
    yesterday = today - timedelta(days=1)
    window = yesterday - timedelta(days=_missing_days(active))
    mult = Decimal(active.get("AD_SPEND_SPIKE", {"params": {}})["params"].get("multiple", "2"))
    out = []
    for (acc, store), days in spend.items():
        prior = [v for d, v in days.items() if d < yesterday and v > 0]
        recent = [v for d, v in days.items() if window <= d < yesterday and v > 0]
        latest = days.get(yesterday, ZERO)
        if "AD_SPEND_MISSING" in active and recent and latest <= 0:
            out.append(
                _finding(
                    "AD_SPEND_MISSING",
                    {"account": str(acc)},
                    f"An ad account reported spend in the last {_missing_days(active)} days"
                    " but none yesterday",
                    store=store,
                )
            )
        if "AD_SPEND_SPIKE" in active and prior and latest > 0:
            mean = sum(prior, ZERO) / len(prior)
            if mean > 0 and latest > mult * mean:
                out.append(
                    _finding(
                        "AD_SPEND_SPIKE",
                        {"account": str(acc)},
                        f"Yesterday's spend is {latest / mean:.1f}x the recent mean",
                        store=store,
                        condition=str(yesterday),
                    )
                )
    return out


def run(conn, workspace, stores, currency, today, now: datetime, scope=None) -> dict:
    """Raise new alerts (dedup within each rule's TTL) and resolve cleared ones. `scope`: the
    store ids of a filtered run - only their alerts can clear."""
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
        h: ts for h, ts in alerts_repo.recent_hashes(conn, workspace, now - timedelta(hours=720))
    }
    raised = 0
    for rule_type, rule in active.items():
        batch = [dict(f, ts=now) for f in found if f["rule_type"] == rule_type]
        prev = {h: ts for h, ts in recent.items() if any(f["hash"] == h for f in batch)}
        for f in engine.dedup(batch, prev, rule["dedup_ttl_hours"]):
            delivered = {"in_app": now.isoformat()}
            if "email" in rule["channels"]:
                delivered["email"] = "not_configured"
            raised += alerts_repo.insert(
                conn,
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
            )
    current = [f["hash"] for f in found]
    cleared = alerts_repo.clear_resolved(conn, workspace, now, list(active), current, scope)
    return {"findings": len(found), "raised": raised, "cleared": cleared}
