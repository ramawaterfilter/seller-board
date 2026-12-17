"""Alerts engine core (WP-17; CALC-043). Pure: rule checks produce findings; dedup decides
which become alerts. Ad alerts are spend-only (AD_SPEND_MISSING / AD_SPEND_SPIKE, v0.3)."""

import hashlib
import json
from datetime import datetime, timedelta

RULES = {  # rule_type -> (category, default priority, default params, description)
    "OOS_SOON": ("inventory", "major", {}, "Stock covers fewer days than the lead time"),
    "REORDER_DUE": ("inventory", "minor", {}, "The planner says reorder now"),
    "SHIPMENT_DEVIATION": (
        "inventory",
        "minor",
        {"grace_days": 3},
        "Inbound purchase order is late",
    ),
    "COGS_MISSING": ("financial", "major", {"days": 7}, "Products sold without a COGS batch"),
    "UNCLASSIFIED_FEE": ("financial", "minor", {"days": 7}, "Fees not mapped to a P&L line"),
    "AD_SPEND_MISSING": ("advertising", "minor", {"days": 7}, "Ad account stopped reporting spend"),
    "AD_SPEND_SPIKE": (
        "advertising",
        "minor",
        {"multiple": "2"},
        "Yesterday's spend is far above usual",
    ),
    "SOURCE_STALE": ("system", "major", {"hours": 48}, "A store or stock source stopped updating"),
    "COURIER_UNMATCHED": ("system", "minor", {"days": 30}, "Courier charges still unmatched"),
    "SYNC_DEAD": ("system", "major", {}, "A store sync stopped after its automatic retries"),
    # REQ-174 (spec §4.3): a closed month's recomputed close_hash differs from the one at close
    "CLOSED_PERIOD_DRIFT": ("financial", "major", {}, "A closed month's totals changed"),
}


def dedup_hash(rule_type: str, entity: dict, condition: str = "") -> str:
    """CALC-043: hash(type, entity, condition)."""
    body = json.dumps({"t": rule_type, "e": entity, "c": condition}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def dedup(findings: list[dict], previous: dict[str, datetime], ttl_hours: int) -> list[dict]:
    """CALC-043 (GV-044): emit a finding only if the same hash was not raised within the TTL
    (by an earlier alert or an earlier finding in this batch)."""
    seen = dict(previous)
    out = []
    for f in sorted(findings, key=lambda x: x["ts"]):
        last = seen.get(f["hash"])
        if last is not None and f["ts"] - last < timedelta(hours=ttl_hours):
            continue
        seen[f["hash"]] = f["ts"]
        out.append(f)
    return out


def escalated(priority: str, raised_at: datetime, now: datetime, after_hours: int = 24) -> bool:
    """Open major alerts older than `after_hours` escalate (shown, routed again)."""
    return priority == "major" and now - raised_at >= timedelta(hours=after_hours)
