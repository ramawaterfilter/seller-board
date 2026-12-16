"""SCR-121 channel & entity mix, consolidation and intercompany elimination (WP-36, F-M07,
REQ-112 / REQ-181; CALC-101, CALC-100, CALC-110, CALC-026, CALC-081).

- One declared basis: compat Sales or CM net sales (CALC-101), summed per entity x channel.
- Entity rows are the entity view: intercompany B2B included (group_view False). B2B splits
  into external / intercompany by the view's counterparty entity, the predicate add_b2b uses
  to eliminate in the consolidated view (CALC-100).
- Entity money is in the entity's functional currency = the currency of its first store (by
  name); further stores of a mixed-currency entity convert at ledger FX (CALC-026) through the
  engine. Reporting money: fx=ledger -> the book built in the reporting currency (CALC-026);
  fx=period_end -> entity totals x the rate of the period's last day (CALC-081, display only).
- A missing rate nulls the cell (FX_MISSING) and withholds every total it feeds.

# ponytail: no intercompany purchase capture exists yet (no IC flag on POs / receipts), so
# every intercompany invoice is listed as unmatched (IC_MISMATCH) and the unrealised profit in
# the buyer's closing stock (CALC-110) is unknown; call calcs.unrealised_profit when the
# buyer-side purchases and closing stock land.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.b2b.service import credit_notes, invoices
from app.profit.domain import calcs, pnl
from app.profit.domain.pnl import Components
from app.profit.service import report
from sqlalchemy import text

CHANNELS = ("amazon", "shopify", "b2b_external", "b2b_intercompany", "other")
EXTERNAL = tuple(c for c in CHANNELS if c != "b2b_intercompany")
UNREALISED_UNKNOWN = (
    "Unrealised profit in the buyer's closing stock needs the buyer's intercompany purchases "
    "and closing stock; neither is recorded yet, so it is unknown (not zero)."
)


def _ic_docs(conn, workspace, store_ids, start: date, end: date) -> list[dict]:
    """Intercompany B2B documents in the period (b2b.v_posted_sales_fact only)."""
    rows = conn.execute(
        text("""
        SELECT f.doc_id, bool_or(f.doc_kind = 'credit_note') AS credit_note, min(f.day) AS day,
               f.legal_entity_id AS seller_id, se.name AS seller, be.name AS buyer
        FROM b2b.v_posted_sales_fact f
        JOIN ws.legal_entity se ON se.id = f.legal_entity_id
        JOIN ws.legal_entity be ON be.id = f.counterparty_legal_entity_id
        WHERE f.workspace_id = :ws AND f.store_id = ANY(:stores) AND f.day BETWEEN :from AND :to
          AND f.counterparty_legal_entity_id IS NOT NULL
        GROUP BY f.doc_id, f.legal_entity_id, se.name, be.name
        ORDER BY 3, 1"""),
        {"ws": workspace, "stores": store_ids, "from": start, "to": end},
    ).mappings()
    return [dict(r) for r in rows]


def _bucket(cell: report.Cell, ic: set[str]) -> str:
    channel = cell.store["channel"]
    if channel == "b2b":
        return "b2b_intercompany" if cell.detail in ic else "b2b_external"
    return channel if channel in ("amazon", "shopify") else "other"


def mix(conn, workspace, stores: list[dict], start, end, currency: str, basis, fx_mode) -> dict:
    """The SCR-121 matrix with Decimal money (the API formats it)."""
    stores = [s | {"group_view": False} for s in stores]  # entity view: IC B2B included
    entities: dict = {}
    for s in sorted(stores, key=lambda s: (s["entity_name"] is None, s["entity_name"] or "")):
        e = entities.setdefault(
            s["legal_entity_id"],
            {"name": s["entity_name"] or "Unassigned", "currency": s["currency"], "stores": []},
        )
        e["stores"].append(s)
    docs = _ic_docs(conn, workspace, [s["id"] for s in stores], start, end)
    ic = {str(d["doc_id"]) for d in docs}
    flags: set[str] = set()
    lineage: set[int] = set()

    def value(c: Components | None) -> Decimal | None:
        c = c or Components()
        if "FX_MISSING" in c.flags:
            flags.add("FX_MISSING")
            return None
        return pnl.sales(c) if basis == "compat" else pnl.cm_lines(c)["net_sales"]

    def sums(cur: str, group: list[dict]) -> tuple[dict, dict]:
        """(entity, channel) and intercompany-document Components converted into `cur`;
        B2B at document grain so every B2B cell knows its document."""
        cells: dict = defaultdict(Components)
        per_doc: dict = defaultdict(Components)
        for grain, part in (
            ("variant", [s for s in group if s["channel"] != "b2b"]),
            ("order", [s for s in group if s["channel"] == "b2b"]),
        ):
            if not part:
                continue
            book = report.build_book(conn, workspace, part, start, end, cur, grain)
            lineage.update(book.lineage)
            for cell in book.cells:
                key = (cell.store["legal_entity_id"], _bucket(cell, ic))
                cells[key] = cells[key] + cell.c
                if cell.detail in ic:
                    per_doc[cell.detail] = per_doc[cell.detail] + cell.c
        return cells, per_doc

    own: dict = {}  # entity currency -> sums
    for cur in sorted({e["currency"] for e in entities.values()}):
        own[cur] = sums(
            cur, [s for e in entities.values() if e["currency"] == cur for s in e["stores"]]
        )
    fx = report.fx_table(conn, workspace)
    if fx_mode == "ledger":  # CALC-026: entities already in the reporting currency are reused
        foreign = [s for e in entities.values() if e["currency"] != currency for s in e["stores"]]
        cells, per_doc = sums(currency, foreign)
        if currency in own:
            cells, per_doc = cells | own[currency][0], per_doc | own[currency][1]

    def period_end_rate(cur: str) -> Decimal | None:  # CALC-081: last day of the period
        found = fx.rate(cur, currency, end)
        if found is None:
            flags.add("FX_MISSING")
            return None
        lineage.update(found[1])
        return found[0]

    rows = []
    for entity_id, e in entities.items():
        mine, _ = own[e["currency"]]
        local = {ch: value(mine.get((entity_id, ch))) for ch in CHANNELS}
        if fx_mode == "ledger":
            reporting = {ch: value(cells.get((entity_id, ch))) for ch in CHANNELS}
        else:
            rate = period_end_rate(e["currency"])
            reporting = {ch: calcs.period_end_fx([v], rate) for ch, v in local.items()}
        rows.append(
            {
                "kind": "entity",
                "entity_id": entity_id,
                "entity_name": e["name"],
                "entity_currency": e["currency"],
                "cells": {
                    **{ch: {"entity": local[ch], "reporting": reporting[ch]} for ch in CHANNELS},
                    "total": {
                        "entity": calcs.total(local.values()),
                        "reporting": calcs.total(reporting.values()),
                    },
                },
                "shares": calcs.shares(local),
            }
        )

    by_entity = {
        str(r["entity_id"]): {ch: r["cells"][ch]["reporting"] for ch in CHANNELS} for r in rows
    }
    group = calcs.consolidate(by_entity)  # CALC-101 / GV-114
    ic_total = calcs.total(ch["b2b_intercompany"] for ch in by_entity.values())  # null stays null
    external = {ch: calcs.total(r[ch] for r in by_entity.values()) for ch in EXTERNAL}
    rows.append(
        {
            "kind": "elimination",
            "entity_id": None,
            "entity_name": "Intercompany elimination",
            "entity_currency": None,
            "cells": {
                key: {"entity": None, "reporting": None if ic_total is None else 0 - ic_total}
                for key in ("b2b_intercompany", "total")
            },
            "shares": {},
        }
    )
    rows.append(
        {
            "kind": "consolidated",
            "entity_id": None,
            "entity_name": "Consolidated",
            "entity_currency": None,
            "cells": {
                **{ch: {"entity": None, "reporting": v} for ch, v in external.items()},
                "total": {"entity": None, "reporting": group["consolidated"]},
            },
            "shares": calcs.shares(external),
        }
    )

    refs: dict = {}
    if docs:  # display references come from the B2B service, the amounts from the view
        refs = {i["id"]: i["doc_no"] for i in invoices.list_invoices(conn, workspace)}
        refs |= {n["id"]: n["doc_no"] for n in credit_notes.list_notes(conn, workspace)}
    eliminations = []
    for d in docs:
        e = entities[d["seller_id"]]
        if fx_mode == "ledger":
            amount = value(per_doc.get(str(d["doc_id"])))
        else:
            local = value(own[e["currency"]][1].get(str(d["doc_id"])))
            amount = calcs.period_end_fx([local], period_end_rate(e["currency"]))
        eliminations.append(
            {
                "invoice_id": d["doc_id"],
                "invoice_ref": refs.get(d["doc_id"]),
                "doc_kind": "credit_note" if d["credit_note"] else "invoice",
                "day": d["day"],
                "seller_entity": d["seller"],
                "buyer_entity": d["buyer"],
                "amount": amount,
            }
        )
    unmatched = [
        {k: x[k] for k in ("invoice_id", "invoice_ref", "seller_entity", "buyer_entity", "amount")}
        for x in eliminations
        if x["doc_kind"] == "invoice"
    ]
    if unmatched:
        flags.add("IC_MISMATCH")  # CALC-110: both sides must be recorded
    rates = (
        conn.execute(
            text("""SELECT id, base, quote, rate, rate_date AS date, source FROM ws.currency_rate
                    WHERE id = ANY(:ids) ORDER BY base, quote, rate_date"""),
            {"ids": sorted(lineage)},
        )
        .mappings()
        .all()
        if lineage
        else []
    )
    return {
        "channels": list(CHANNELS),
        "rows": rows,
        "fx_rates": [dict(r) for r in rates],
        "eliminations": eliminations,
        "unrealised": {
            "status": "unknown",
            "ic_sales": None,
            "ic_cost": None,
            "unsold_share": None,
            "amount": None,
            "detail": UNREALISED_UNKNOWN,
        },
        "unmatched": unmatched,
        "flags": sorted(flags),
        "status": "incomplete" if "FX_MISSING" in flags else "complete",
    }
