"""Re-statement of upload-fed facts from the active records (WP-23, REQ-186, CALC-079)."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from app.ingestion.domain import uploads as dom
from app.ingestion.repo import uploads as repo
from app.ledger.domain.facts import SpendDay
from app.ledger.service.writer import StoreRef, ingest

AD_PLATFORM = {"amazon": "amazon_ads", "walmart": "walmart_connect"}


def _month_days(month: str) -> list[date]:
    first = date.fromisoformat(f"{month}-01")
    n = calendar.monthrange(first.year, first.month)[1]
    return [first + timedelta(days=i) for i in range(n)]


def sync_ad_days(
    conn, workspace, store: dict, ref: StoreRef, days: set[str], nonce: str
) -> list[str]:
    """Re-state the store's upload ad spend for the months of `days` from the active records
    (CALC-079: one spend_source; the account is settlement-fed so its days are actuals, source
    'api'). An advertising credit on a day without charges nets against the month's later
    charges (spend is never negative); an excess credit at month end is reported, not booked.
    Returns the warnings."""
    if not days:
        return []
    warnings, facts = [], []
    for month in sorted({d[:7] for d in days}):
        span = _month_days(month)
        totals = repo.ad_totals(conn, workspace, store["id"], span)
        carry = Decimal(0)
        for d in span:
            net = Decimal(totals.get(d, 0)) + carry
            carry, spend = (net, Decimal(0)) if net < 0 else (Decimal(0), net)
            if d in totals or d.isoformat() in days:
                facts.append(
                    SpendDay(
                        AD_PLATFORM[store["channel"]],
                        f"UPLOAD-{store['id']}",
                        d,
                        spend,
                        store["currency"],
                        "api",
                    )
                )
        if carry < 0:  # ponytail: credits net within the month only; excess is named, not carried
            warnings.append(
                f"Advertising credits of {-carry} {store['currency']} in {month} exceed the"
                " month's advertising charges; the excess is not booked as negative spend."
            )
    ingest(conn, ref, facts, cause="manual_edit", nonce=nonce)
    return warnings


def _orders_by_id(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["order_id"], []).append(r)
    return out


def restate_orders(conn, workspace, store, ref, touched: set[str], undone: list[dict], nonce):
    """Re-ingest every touched order from its active rows; an order with none left is restated
    as status 'undone' with zeroed lines (write_order restates or posts a closed-month delta)."""
    active = _orders_by_id(
        list(repo.active_records(conn, workspace, store["id"], "orders").values())
    )
    live = {o: rows for o, rows in active.items() if o in touched}
    gone = {
        o: rows for o, rows in _orders_by_id(undone).items() if o in touched and o not in active
    }
    facts = dom.order_facts(
        live, store["timezone"], store["tax_basis"], store["currency"], "imported"
    )
    facts += dom.order_facts(
        gone, store["timezone"], store["tax_basis"], store["currency"], "undone"
    )
    return ingest(conn, ref, facts, cause="manual_edit", nonce=nonce)
