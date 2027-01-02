"""Book building: ledger aggregates -> converted cells (CALC-026 FX at the store-local day's
rate; a missing rate flags FX_MISSING and the money is reported as null, never as zero).
Posted B2B documents and expenses join the same cells."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import cache
from uuid import UUID

from app.profit.domain import calcs, pnl
from app.profit.domain.pnl import Components
from app.profit.repo import b2b as b2b_read
from app.profit.repo import courier as courier_read
from app.profit.repo import read
from app.profit.service.cells import ALLOCATION_QUANTUM, ZERO, Book, Cell
from app.profit.service.fulfilment import (
    add_courier_unallocated,
    add_fulfilment,
    add_late_courier,
    add_late_fee_reversals,
    add_returns,
    courier_actuals,
    presence,
)
from app.profit.service.fx import Fx


class Lookups:
    """Workspace-wide reads a book needs (FX rates, labels, cost profiles, fee rules, active
    stores), read once and shared by every book one request builds (compare, trends, mix,
    per-store close totals). Build it after the request's writes, never before."""

    def __init__(self, conn, workspace: UUID):
        self._conn, self._workspace, self._seen = conn, workspace, {}

    def get(self, name: str):  # a read.<name>(conn, workspace) result
        if name not in self._seen:
            self._seen[name] = getattr(read, name)(self._conn, self._workspace)
        return self._seen[name]


def build_book(
    conn,
    workspace: UUID,
    stores: list[dict],
    start: date,
    end: date,
    currency: str,
    grain: str = "variant",
    lookups: Lookups | None = None,
) -> Book:
    look = lookups or Lookups(conn, workspace)
    fx = Fx(look.get("rates"))
    book = Book(currency, [], labels=look.get("variant_labels"), grain=grain)
    by_id = {s["id"]: s for s in stores}
    ids = list(by_id)

    def convert(amount, source: str, day: date, c: Components) -> Decimal:
        if amount is None:
            return None
        found = fx.rate(source, currency, day)
        if found is None:
            c.flags.add("FX_MISSING")
            return ZERO  # never shown: FX_MISSING nulls the money on the wire
        book.lineage.update(found[1])
        return calcs.fx(Decimal(amount), found[0])

    def finish(cell: Cell):
        if cell.store["channel_kind"] == "d2c":
            cell.c.d2c_sales = pnl.sales(cell.c)
        book.cells.append(cell)

    for row in read.line_aggregates(conn, workspace, ids, start, end, grain):
        store, c = by_id[row["store_id"]], Components()
        cv = lambda v, c=c, row=row: convert(v, row["currency"], row["day"], c)  # noqa: E731
        c.gross, c.promo, c.shipping_charged = (
            cv(row["gross"]),
            cv(row["promo"]),
            cv(row["shipping"]),
        )
        c.output_tax = cv(row["tax"])
        if store["tax_basis"] == "exclusive":
            c.tax_exclusive_sales = c.output_tax
        c.units = int(row["units"])
        c.cogs = (
            None
            if row["cogs_missing"] or row["cogs"] is None
            else convert(row["cogs"], row["cogs_currency"], row["day"], c)
        )
        finish(Cell(store, row["day"], row["variant_id"], c, int(row["orders"]), row["detail"]))
    for row in read.refund_aggregates(conn, workspace, ids, start, end, grain):
        store, c = by_id[row["store_id"]], Components()
        c.refunded = convert(row["refunded"], row["currency"], row["day"], c)
        c.refunded_tax = convert(row["refunded_tax"], row["currency"], row["day"], c)
        if store["tax_basis"] == "exclusive":
            c.tax_exclusive_refunds = c.refunded_tax
        c.returned_units, c.sellable_returns = int(row["qty"]), int(row["sellable"])
        if row["cogs_unknown"]:
            c.cogs = None  # restoration unknown, like the sale's own COGS (GV-018)
        elif row["cogs_restored"]:
            c.cogs = -convert(row["cogs_restored"], row["cogs_currency"], row["day"], c)  # CALC-009
        finish(Cell(store, row["day"], row["variant_id"], c, detail=row["detail"]))
    for row in read.fee_aggregates(conn, workspace, ids, start, end, grain):
        store, c = by_id[row["store_id"]], Components()
        amount = convert(row["amount"], row["currency"], row["day"], c)
        target = {"payment_fee": "payment_fees", "unclassified": "unclassified_fees"}.get(
            row["pnl_line"], "other_fees"
        )
        setattr(c, target, amount)
        finish(Cell(store, row["day"], None, c, detail=row["detail"]))
    for row in read.spend_aggregates(conn, workspace, ids, start, end):
        store, c = by_id[row["store_id"]], Components()
        c.ad_spend = convert(row["spend"], row["currency"], row["day"], c)
        if row["estimate"]:
            c.flags.add("AD_SPEND_ESTIMATE")  # CSV spend is labelled "est." (rule 15)
        if row["memo"]:
            c.flags.add("AD_SPEND_MEMO")  # a second source that day is excluded (CALC-079)
        finish(Cell(store, row["day"], None, c))
    for row in read.order_counts(conn, workspace, ids, start, end, grain):
        c = Components(orders=int(row["orders"]))
        finish(Cell(by_id[row["store_id"]], row["day"], None, c, detail=row["detail"]))
    add_b2b(conn, workspace, book, by_id, ids, start, end, convert, grain)
    actuals = courier_actuals(courier_read.courier_actuals(conn, workspace, ids, start, end))
    present = presence(
        courier_read.courier_actuals(conn, workspace, ids, start, end, presence=True)
    )
    lines = cache(lambda: read.order_cost_lines(conn, workspace, ids, start, end))  # read once
    costs = (actuals, present, look, lines)
    add_fulfilment(conn, workspace, book, by_id, ids, start, end, convert, *costs)
    add_returns(conn, workspace, book, by_id, ids, start, end, convert, *costs)
    add_late_courier(conn, workspace, book, by_id, ids, start, end, convert, actuals, present, look)
    add_late_fee_reversals(conn, workspace, book, by_id, ids, start, end, convert, look)
    add_courier_unallocated(conn, workspace, book, by_id, ids, start, end, convert)
    add_expenses(conn, workspace, book, by_id, start, end, convert, look)
    return book


def add_b2b(conn, workspace, book: Book, by_id: dict, ids, start, end, convert, grain) -> None:
    """Posted B2B documents (WP-31; CALC-095 / CALC-096 / CALC-101). GST is charged on top, so it
    is tax-exclusive output tax; credit notes are refunds of principal and tax; free (FOC) units
    are 'Free goods & samples' (an expense, never Sales or COGS); freight borne is a shipping
    cost."""
    b2b = [i for i in ids if by_id[i]["channel"] == "b2b"]
    if not b2b:
        return
    eliminate = any(s.get("group_view") for s in by_id.values())
    for row in b2b_read.b2b_aggregates(conn, workspace, b2b, start, end, eliminate, grain):
        store, c, day = by_id[row["store_id"]], Components(), row["day"]
        cv = lambda v, c=c, day=day, cur=row["currency"]: convert(v, cur, day, c)  # noqa: E731 - base currency of the document
        cost = None if row["cost_missing"] else row["cost"]
        if cost is not None:  # the batch's own currency (P10): converted, never dropped
            cost = convert(cost, row["cost_currency"] or row["currency"], day, c)
        if row["doc_kind"] == "invoice" and row["foc"]:
            c.variable_expenses = cost  # GV-018: unknown stays None
            if cost is None:
                c.flags.add("COGS_MISSING")
        elif row["doc_kind"] == "invoice":
            c.gross, c.output_tax = cv(row["taxable"]), cv(row["tax"])
            c.tax_exclusive_sales = c.output_tax
            c.units = int(row["qty"])
            c.cogs = cost
        elif row["doc_kind"] == "freight" and row["taxable"] >= 0:
            c.shipping_charged, c.output_tax = cv(row["taxable"]), cv(row["tax"])
            c.tax_exclusive_sales = c.output_tax
            c.shipping_costs = cv(row["freight_borne"])
            if row["freight_borne"]:
                book.configured.add("shipping")  # show the line the freight cost lands on
        else:  # credit notes (and the freight they reverse): refunds of principal and GST
            c.refunded, c.refunded_tax = cv(-row["taxable"]), cv(-row["tax"])
            c.tax_exclusive_refunds = c.refunded_tax
            c.returned_units = int(-row["qty"])
            if row["sellable"]:  # CALC-096: a sellable return un-bills its units, like SCR-127
                c.sellable_returns = c.returned_units
                if cost is None:
                    c.cogs = None
                    c.flags.add("COGS_MISSING")
                else:
                    c.cogs = cost  # qty is negative here: a COGS restoration (CALC-009)
        book.cells.append(
            Cell(
                store,
                day,
                row["variant_id"],
                c,
                int(row["docs"]) if row["doc_kind"] == "invoice" else 0,
                row["detail"],
            )
        )
    for row in b2b_read.b2b_doc_counts(conn, workspace, b2b, start, end, eliminate, grain):
        book.cells.append(
            Cell(
                by_id[row["store_id"]],
                row["day"],
                None,
                Components(orders=int(row["orders"])),
                detail=row["detail"],
            )
        )


def add_expenses(
    conn, workspace, book: Book, by_id: dict, start: date, end: date, convert, lookups=None
):
    """WP-10: indirect expenses (CALC-024 recognition) and variable rules (CALC-091) become
    store-day expense cells. A workspace-wide indirect expense is allocated across every
    active store by that day's sales share (equal split on a day without sales), so a
    single-store view shows its share and the consolidated view sums back exactly (CALC-023)."""
    rules = read.expenses(conn, workspace, start, end)
    if not rules:
        return
    all_stores = (lookups or Lookups(conn, workspace)).get("active_store_ids")
    weights: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    unweighable: set = set()  # days where a store's sales share is unknown (no FX rate)
    for row in read.daily_store_sales(conn, workspace, start, end):
        probe = Components()
        weights[(row["store_id"], row["day"])] += convert(
            row["sales"], row["currency"], row["day"], probe
        )
        if "FX_MISSING" in probe.flags:
            unweighable.add(row["day"])
    per_store_day: dict[tuple, Components] = defaultdict(Components)
    for cell in book.cells:
        key = (cell.store["id"], cell.day)
        per_store_day[key] = per_store_day[key] + cell.c
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    for rule in rules:
        for day in days:
            if day < rule["starts_on"] or (rule["ends_on"] and day > rule["ends_on"]):
                continue
            if rule["kind"] == "indirect":
                raw = calcs.recognized_on(
                    rule["frequency"], rule["amount"], rule["starts_on"], rule["ends_on"], day
                )
                if not raw:
                    continue  # nothing recognized today (a rate was not needed)
                c = Components()
                amount = convert(raw, rule["currency"], day, c)  # ZERO + FX_MISSING if no rate
                targets = [rule["store_id"]] if rule["store_id"] else all_stores
                if len(targets) > 1 and day in unweighable:
                    c.flags.add("FX_MISSING")  # the split is unknown: shares go null, not 0
                shares = [max(weights[(s, day)], ZERO) for s in targets]
                if not any(shares):
                    shares = [Decimal(1)] * len(targets)
                for store_id, part in zip(
                    targets, calcs.allocate(amount, shares, ALLOCATION_QUANTUM), strict=True
                ):
                    # CALC-013: a recognized expense without a rate is kept as a flagged cell
                    # (money null on the wire), never dropped as a silent zero
                    if store_id in by_id and (part or "FX_MISSING" in c.flags):
                        book.cells.append(
                            Cell(
                                by_id[store_id],
                                day,
                                None,
                                Components(indirect_expenses=part, flags=set(c.flags)),
                            )
                        )
                continue
            stores = [rule["store_id"]] if rule["store_id"] else list(by_id)
            for store_id in stores:
                if store_id not in by_id:
                    continue
                base = per_store_day.get((store_id, day))
                if base is None:
                    continue
                multiplier = {"per_order": base.orders, "per_unit": base.units}
                if not multiplier.get(rule["calc_basis"], 1):
                    continue  # nothing to multiply: zero whatever the rate
                c = Components()
                unit_amount = (
                    convert(rule["amount"], rule["currency"], day, c)
                    if rule["amount"] is not None
                    else None
                )
                value = calcs.variable_expense(
                    rule["calc_basis"],
                    rate=rule["rate"],
                    amount=unit_amount,
                    sales=pnl.sales(base),
                    orders=base.orders,
                    units=base.units,
                    ad_spend=base.ad_spend,
                )
                if not value and "FX_MISSING" not in c.flags:
                    continue  # CALC-091: a converted-without-rate amount stays, flagged
                target = "ad_expenses" if rule["show_under_advertising"] else "variable_expenses"
                c = Components(flags=set(c.flags), **{target: value})
                book.cells.append(Cell(by_id[store_id], day, None, c))
