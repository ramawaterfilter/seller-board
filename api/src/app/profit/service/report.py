"""Profit reporting service: ledger aggregates -> converted cells -> tiles / P&L / products.

FX (CALC-026): every amount is converted at the rate dated on its store-local day (order /
posted date policy) with workspace manual rates first (direct, inverse, or through one
pivot currency). The rate ids used are returned as lineage. A missing rate flags
FX_MISSING and the money is reported as null, never as zero.
"""

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from app.profit.domain import calcs, pnl
from app.profit.domain.pnl import Components
from app.profit.repo import b2b as b2b_read
from app.profit.repo import read

ZERO = Decimal("0")
ALLOCATION_QUANTUM = Decimal("0.0001")  # NUMERIC(18,4) storage precision


class Fx:
    def __init__(self, rows: list[dict]):
        self.rates: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for row in rows:  # sorted by date; workspace rows win ties over shared rows
            self.rates[(row["base"], row["quote"])].append(row)
        for series in self.rates.values():
            series.sort(key=lambda r: (r["rate_date"], r["own"]))

    def _latest(self, base: str, quote: str, day: date):
        candidates = [r for r in self.rates.get((base, quote), []) if r["rate_date"] <= day]
        return candidates[-1] if candidates else None

    def _hop(self, base: str, quote: str, day: date):
        if base == quote:
            return Decimal(1), []
        if row := self._latest(base, quote, day):
            return row["rate"], [row["id"]]
        if row := self._latest(quote, base, day):
            return Decimal(1) / row["rate"], [row["id"]]
        return None

    def rate(self, base: str, quote: str, day: date):
        """(rate, [currency_rate ids]) or None."""
        if direct := self._hop(base, quote, day):
            return direct
        pivots = {q for b, q in self.rates if b == base} | {b for b, q in self.rates if q == base}
        for pivot in sorted(pivots):
            first, second = self._hop(base, pivot, day), self._hop(pivot, quote, day)
            if first and second:
                return first[0] * second[0], first[1] + second[1]
        return None


@dataclass
class Cell:
    store: dict
    day: date
    variant: UUID | None
    c: Components
    product_orders: int = 0
    detail: str | None = None  # region key or order id when the book is built at that grain


@dataclass
class Book:
    """All converted cells for a scope and date range."""

    currency: str
    cells: list[Cell]
    lineage: set[int] = field(default_factory=set)
    labels: dict = field(default_factory=dict)
    configured: set[str] = field(default_factory=set)  # profile kinds that exist (lines shown)
    grain: str = "variant"  # variant | region | order (detail key on order-linked cells)


def region_key(country: str | None, region: str | None) -> str:
    """CALC-111 (GV-149): the key read.region_sql builds, for rows read in Python."""
    if not country:
        return "UNKNOWN"
    return f"{country}-{region}" if region else country


def detail_of(book: "Book", order_id, country, region) -> str | None:
    if book.grain == "order":
        return str(order_id)
    if book.grain == "region":
        return region_key(country, region)
    return None


def context(conn, workspace, user_id, entity: str, channel: str, store: str, currency: str):
    """Visible stores after the entity / channel / store filter, the reporting currency and
    today in the store (one store) or workspace timezone."""
    settings = read.workspace_settings(conn, workspace)
    stores = scope_stores(read.visible_stores(conn, workspace, user_id), entity, channel, store)
    tz = stores[0]["timezone"] if len(stores) == 1 else settings["timezone"]
    return stores, currency or settings["reporting_currency"], today_in(tz)


def order_headers(conn, workspace, order_ids: list) -> dict:
    """Display facts for orders (reference, local time, store, destination) for other contexts."""
    return read.order_headers(conn, workspace, order_ids)


def fx_table(conn, workspace) -> "Fx":
    """Manual-rate converter (CALC-026) for other contexts: fx.rate(base, quote, day)."""
    return Fx(read.rates(conn, workspace))


def first_day(conn, workspace, stores: list[dict]) -> date | None:
    """Earliest sale in scope: ledger orders or posted B2B documents."""
    if not stores:
        return None
    ids = [s["id"] for s in stores]
    days = [read.first_order_day(conn, workspace, ids), b2b_read.first_day(conn, workspace, ids)]
    return min((d for d in days if d is not None), default=None)


def scope_stores(stores: list[dict], entity: str, channel: str, store: str) -> list[dict]:
    """Filtered stores; each carries group_view (consolidated entity view: intercompany B2B
    sales are eliminated, CALC-101)."""
    group = entity in ("", "consolidated")
    return [
        s | {"group_view": group}
        for s in stores
        if (entity in ("", "consolidated") or str(s["legal_entity_id"]) == entity)
        and (not channel or s["channel"] == channel)
        and (not store or str(s["id"]) == store)
    ]


def build_book(
    conn,
    workspace: UUID,
    stores: list[dict],
    start: date,
    end: date,
    currency: str,
    grain: str = "variant",
) -> Book:
    fx = Fx(read.rates(conn, workspace))
    book = Book(currency, [], labels=read.variant_labels(conn, workspace), grain=grain)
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
        finish(Cell(store, row["day"], None, c))
    for row in read.order_counts(conn, workspace, ids, start, end, grain):
        c = Components(orders=int(row["orders"]))
        finish(Cell(by_id[row["store_id"]], row["day"], None, c, detail=row["detail"]))
    add_b2b(conn, workspace, book, by_id, ids, start, end, convert, grain)
    actuals = courier_actuals(read.courier_actuals(conn, workspace, ids))
    add_fulfilment(conn, workspace, book, by_id, ids, start, end, convert, actuals)
    add_returns(conn, workspace, book, by_id, ids, start, end, convert, actuals)
    add_courier_unallocated(conn, workspace, book, by_id, ids, start, end, convert)
    add_expenses(conn, workspace, book, by_id, start, end, convert)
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
        cv = lambda v, c=c, day=day: convert(v, "INR", day, c)  # noqa: E731 - amounts are INR here
        cost = None if row["cost_missing"] else row["cost"]
        if row["doc_kind"] == "invoice" and row["foc"]:
            c.variable_expenses = cv(cost) if cost is not None else ZERO
            if cost is None:
                c.flags.add("COGS_MISSING")
        elif row["doc_kind"] == "invoice":
            c.gross, c.output_tax = cv(row["taxable"]), cv(row["tax"])
            c.tax_exclusive_sales = c.output_tax
            c.units = int(row["qty"])
            c.cogs = None if cost is None else cv(cost)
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


def courier_actuals(rows: list[dict]) -> dict:
    """order_id -> {store_id, day, shipping: [(amount, currency)], returns: [...]} with only
    the components the courier actually charged (CALC-105: per component)."""
    out: dict = {}
    for r in rows:
        a = out.setdefault(
            r["order_id"],
            {
                "store_id": r["store_id"],
                "day": r["day"],
                "country": r["ship_country"],
                "region": r["ship_region"],
                "shipping": [],
                "returns": [],
            },
        )
        for key in ("shipping", "returns"):
            if r[key]:
                a[key].append((r[key], r["currency"]))
    return out


def add_courier_unallocated(conn, workspace, book: Book, by_id: dict, ids, start, end, convert):
    """Spec §3.8: unmatched courier cost stays in totals as store-level shipping cost on the
    invoice day (COURIER_UNMATCHED); held invoices only raise COURIER_INVOICE_UNBALANCED."""
    for row in read.courier_unallocated(conn, workspace, ids, start, end):
        c = Components(shipping_costs=ZERO)
        c.shipping_costs = convert(row["amount"], row["currency"], row["day"], c)
        c.flags.add("COURIER_UNMATCHED")
        book.configured.add("shipping")
        book.cells.append(Cell(by_id[row["store_id"]], row["day"], None, c))
    for row in read.courier_held(conn, workspace, ids, start, end):
        c = Components()
        c.flags.add("COURIER_INVOICE_UNBALANCED")
        book.cells.append(Cell(by_id[row["store_id"]], row["day"], None, c))


def add_fulfilment(
    conn, workspace, book: Book, by_id: dict, ids, start: date, end: date, convert, actuals=None
):
    """WP-13 / WP-35 per-order estimates: shipping (CALC-020, product-specific profile beats
    the latest general one, mixed orders by the store's sum | highest policy), pick & pack
    (CALC-021) and a payment-fee estimate (CALC-022) only where no actual fee exists. A kind
    with profiles but no profile for an order is unknown (None + flag), never zero. A matched
    courier charge replaces the shipping estimate of its order (CALC-105, GV-117)."""
    actuals = actuals or {}
    shipped = {k for k, a in actuals.items() if a["shipping"]}
    profiles = read.fulfilment_profiles(conn, workspace)
    rules = read.payment_fee_rules(conn, workspace)
    shipping = [p for p in profiles if p["kind"] == "shipping"]
    picking = [p for p in profiles if p["kind"] == "pick_pack"]
    book.configured |= {
        kind for kind, items in (("shipping", shipping or shipped), ("pick_pack", picking)) if items
    }
    if not (shipping or picking or rules or shipped):
        return
    orders: dict = defaultdict(list)
    for row in read.order_cost_lines(conn, workspace, ids, start, end):
        orders[row["order_id"]].append(row)
    for lines in orders.values():
        head = lines[0]
        store, day = by_id[head["store_id"]], head["day"]
        c = Components(shipping_costs=ZERO, pick_pack=ZERO)
        mine = lambda items: [p for p in items if p["store_id"] in (None, store["id"])]  # noqa: E731
        estimated = bool(picking)
        if head["order_id"] in shipped:  # actual replaces estimate, never both
            c.shipping_costs = sum(
                (convert(a, cur, day, c) for a, cur in actuals[head["order_id"]]["shipping"]), ZERO
            )
        elif not shipping:  # actuals only, no profile: not modelled, but say it is partial
            c.flags.add("COURIER_PARTIAL")
        else:
            estimated = True
            costs = []
            for line in lines:
                profile = calcs.effective_profile(mine(shipping), day, line["variant_id"])
                if profile is None:
                    costs = None
                    break
                costs.append(
                    convert(profile["cost_per_unit"] * line["qty"], profile["currency"], day, c)
                )
            c.shipping_costs = (
                None
                if costs is None
                else calcs.mixed_order_shipping(costs, store["shipping_policy"])
            )
        if picking:
            profile = calcs.effective_profile(mine(picking), day)
            items = sum(line["qty"] for line in lines)
            c.pick_pack = (
                None
                if profile is None
                else convert(
                    calcs.pick_pack(
                        profile["per_order"],
                        profile["per_item"],
                        items,
                        profile["first_x"],
                        profile["first_x_rate"],
                    ),
                    profile["currency"],
                    day,
                    c,
                )
            )
        if rules and not head["has_actual_payment_fee"]:
            candidates = [
                r
                for r in rules
                if r["store_id"] in (None, store["id"])
                and r["payment_method"] in ("any", head["payment_method"])
                and r["starts_on"] <= day
                and (r["ends_on"] is None or r["ends_on"] >= day)
            ]
            if candidates:
                rule = max(
                    candidates,
                    key=lambda r: (
                        r["store_id"] is not None,
                        r["payment_method"] != "any",
                        r["starts_on"],
                    ),
                )
                if rule["mode"] == "rule":
                    estimate = calcs.payment_fee_estimate(
                        convert(head["order_total"], head["currency"], day, c),
                        rule["platform_pct"],
                        rule["gateway_pct"],
                        convert(rule["fixed_fee"], rule["currency"], day, c),
                    )
                    c.payment_fees = -estimate
                    c.flags.add("PAYMENT_FEE_ESTIMATE")
                else:
                    c.flags.add("PAYMENT_FEE_PENDING")  # 'Auto' waits for the actual fee
        if estimated:
            c.flags.add("FULFILMENT_ESTIMATE")  # profiles until courier actuals (CALC-105)
        detail = detail_of(book, head["order_id"], head["ship_country"], head["ship_region"])
        book.cells.append(Cell(store, day, None, c, detail=detail))


def add_returns(conn, workspace, book: Book, by_id: dict, ids, start, end, convert, actuals=None):
    """CALC-077 return costs per returned order and posted day (return shipping per item,
    processing per package and item, destination-country surcharge) and the CALC-104 RTO
    return leg (return shipping per item on the order day; the forward leg and COD fee stay
    in their own lines). A covered kind with no profile for an order is unknown, never 0.
    Actual courier return / RTO charges replace the estimate for their order (CALC-105) and
    are booked on the order day."""
    actuals = actuals or {}
    returned = {k for k, a in actuals.items() if a["returns"]}
    profiles = read.return_cost_profiles(conn, workspace)
    if not (profiles or returned):
        return
    book.configured.add("returns")
    for order_id in returned:
        a = actuals[order_id]
        if a["store_id"] in by_id and start <= a["day"] <= end:
            c = Components(return_costs=ZERO)
            c.return_costs = sum((convert(x, cur, a["day"], c) for x, cur in a["returns"]), ZERO)
            detail = detail_of(book, order_id, a["country"], a["region"])
            book.cells.append(Cell(by_id[a["store_id"]], a["day"], None, c, detail=detail))

    def cell(store, day, items, packages, country, rto, order_id, region):
        c = Components(return_costs=ZERO)
        detail = detail_of(book, order_id, country, region)
        if not profiles:  # courier actuals only: other returns are not modelled (partial)
            c.flags.add("COURIER_PARTIAL")
            book.cells.append(Cell(store, day, None, c, detail=detail))
            return
        mine = [p for p in profiles if p["store_id"] in (None, store["id"])]
        profile = calcs.effective_profile(mine, day)
        if profile is None:
            c.return_costs = None
        else:
            parts = calcs.return_costs(
                items,
                0 if rto else packages,
                profile["return_ship_per_item"],
                profile["proc_per_package"],
                ZERO if rto else profile["proc_per_item"],
                ZERO if rto else Decimal(profile["surcharges"].get(country or "", "0")),
            )
            c.return_costs = convert(sum(parts.values(), ZERO), profile["currency"], day, c)
            c.flags.add("FULFILMENT_ESTIMATE")  # profile estimate until courier actuals
        book.cells.append(Cell(store, day, None, c, detail=detail))

    for row in read.return_lines(conn, workspace, ids, start, end):
        if row["order_id"] in returned:
            continue
        store = by_id[row["store_id"]]
        cell(
            store,
            row["day"],
            int(row["items"]),
            int(row["packages"]),
            row["ship_country"],
            False,
            row["order_id"],
            row["ship_region"],
        )
    rto: dict = {}
    # ponytail: re-reads order lines; share one read with add_fulfilment if volume grows.
    for row in read.order_cost_lines(conn, workspace, ids, start, end):
        if row["rto"] and row["order_id"] not in returned:
            head = rto.setdefault(row["order_id"], [row, 0])
            head[1] += row["qty"]
    for head, items in rto.values():
        cell(
            by_id[head["store_id"]],
            head["day"],
            items,
            1,
            head["ship_country"],
            True,
            head["order_id"],
            head["ship_region"],
        )


def add_expenses(conn, workspace, book: Book, by_id: dict, start: date, end: date, convert):
    """WP-10: indirect expenses (CALC-024 recognition) and variable rules (CALC-091) become
    store-day expense cells. A workspace-wide indirect expense is allocated across every
    active store by that day's sales share (equal split on a day without sales), so a
    single-store view shows its share and the consolidated view sums back exactly (CALC-023)."""
    rules = read.expenses(conn, workspace, start, end)
    if not rules:
        return
    all_stores = read.active_store_ids(conn, workspace)
    weights: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for row in read.daily_store_sales(conn, workspace, start, end):
        probe = Components()
        weights[(row["store_id"], row["day"])] += convert(
            row["sales"], row["currency"], row["day"], probe
        )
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
                c = Components()
                amount = convert(
                    calcs.recognized_on(
                        rule["frequency"], rule["amount"], rule["starts_on"], rule["ends_on"], day
                    ),
                    rule["currency"],
                    day,
                    c,
                )
                if not amount:
                    continue
                targets = [rule["store_id"]] if rule["store_id"] else all_stores
                shares = [max(weights[(s, day)], ZERO) for s in targets]
                if not any(shares):
                    shares = [Decimal(1)] * len(targets)
                for store_id, part in zip(
                    targets, calcs.allocate(amount, shares, ALLOCATION_QUANTUM), strict=True
                ):
                    if store_id in by_id and part:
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
                if not value:
                    continue
                target = "ad_expenses" if rule["show_under_advertising"] else "variable_expenses"
                c = Components(flags=set(c.flags), **{target: value})
                book.cells.append(Cell(by_id[store_id], day, None, c))


def total(cells, start: date | None = None, end: date | None = None) -> Components:
    result = Components()
    for cell in cells:
        if (start is None or cell.day >= start) and (end is None or cell.day <= end):
            result = result + cell.c
    return result


# --- periods (store timezone drives Today / MTD; boundaries server-side) -----------------


def today_in(tz: str) -> date:
    return datetime.now(ZoneInfo(tz)).date()


def month_start(day: date) -> date:
    return day.replace(day=1)


def shift_month(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def resolve_period(
    key: str,
    today: date,
    first_day: date | None,
    start: date | None = None,
    end: date | None = None,
) -> tuple[date, date]:
    if key == "custom" and start and end and start <= end:
        return start, end
    if key == "today":
        return today, today
    if key == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if key == "last_month":
        last = month_start(today) - timedelta(days=1)
        return month_start(last), last
    if key == "all":
        return first_day or today, today
    return month_start(today), today  # mtd (default)


def tiles(book: Book, today: date) -> list[dict]:
    """Today / Yesterday / MTD / forecast / Last month with CALC-108 comparisons."""
    yesterday = today - timedelta(days=1)
    mtd_from = month_start(today)
    prior_mtd_from = shift_month(mtd_from, -1)
    prior_mtd_to = shift_month(today, -1)
    last_to = mtd_from - timedelta(days=1)
    last_from = month_start(last_to)
    elapsed, days = today.day, calendar.monthrange(today.year, today.month)[1]
    cells = book.cells
    spec = [
        ("today", today, today, (yesterday, yesterday)),
        ("yesterday", yesterday, yesterday, (yesterday - timedelta(days=1),) * 2),
        ("mtd", mtd_from, today, (prior_mtd_from, prior_mtd_to)),
        ("last_month", last_from, last_to, None),
    ]
    out = []
    for key, start, end, prior in spec:
        current = total(cells, start, end)
        tile = {
            "key": key,
            "from": start,
            "to": end,
            "components": current,
            "prior": None,
            "prior_components": None,
        }
        if prior:
            tile["prior"] = {"from": prior[0], "to": prior[1]}
            tile["prior_components"] = total(cells, *prior)
        out.append(tile)
        if key == "mtd":
            out.append(
                {
                    "key": "forecast",
                    "from": mtd_from,
                    "to": today,
                    "components": current,
                    "scale": (elapsed, days),
                    "prior": None,
                    "prior_components": None,
                }
            )
    return out


def compare_range(start: date, end: date, mode: str) -> tuple[date, date] | None:
    """REQ-118 comparison window: the same number of days just before (previous) or the same
    dates one year earlier (yoy; 29 Feb maps to 28 Feb)."""
    if mode == "previous":
        days = (end - start).days + 1
        return start - timedelta(days=days), start - timedelta(days=1)
    if mode == "yoy":

        def shift(d: date) -> date:
            return d.replace(year=d.year - 1, day=28 if (d.month, d.day) == (2, 29) else d.day)

        return shift(start), shift(end)
    return None


def period_key(day: date, grain: str) -> str:
    return day.isoformat() if grain == "day" else day.strftime("%Y-%m")


def by_period(book: Book, grain: str) -> dict[str, Components]:
    grouped: dict[str, Components] = defaultdict(Components)
    for cell in book.cells:
        key = period_key(cell.day, grain)
        grouped[key] = grouped[key] + cell.c
    return dict(sorted(grouped.items()))


def group_key(cell: Cell, group_by: str):
    if group_by in ("region", "order"):
        return cell.detail, None
    if group_by == "store":
        return str(cell.store["id"]), cell.store["name"]
    if group_by == "entity":
        return str(cell.store["legal_entity_id"]), cell.store["entity_name"] or "Unassigned"
    if group_by == "channel":
        return cell.store["channel"], cell.store["channel"]
    return (str(cell.variant) if cell.variant else "unmapped"), None


def products(book: Book, group_by: str) -> list[dict]:
    """Product (or store / entity / channel) rows. Store-level payment fees and ad spend are
    allocated to the store's rows by compat Sales share (CALC-023, conservation exact); other
    store-level amounts go to an explicit 'Unallocated' row so totals always reconcile."""
    rows: dict[tuple, Components] = defaultdict(Components)
    orders: dict[tuple, int] = defaultdict(int)
    store_level: dict[UUID, Components] = defaultdict(Components)
    by_detail = group_by in ("region", "order")  # rows are destinations or orders
    for cell in book.cells:
        if (
            (cell.detail is None)
            if by_detail
            else (cell.variant is None and not cell.c.units and not cell.c.returned_units)
        ):
            store_level[cell.store["id"]] = store_level[cell.store["id"]] + cell.c
        else:
            key = (group_key(cell, group_by), cell.store["id"])
            rows[key] = rows[key] + cell.c
            # order-count cells carry distinct orders per destination / order
            orders[key] += cell.c.orders if by_detail else cell.product_orders
    unallocated = Components()
    for store_id, level in store_level.items():
        keys = [k for k in rows if k[1] == store_id]
        weights = [max(pnl.sales(rows[k]), ZERO) for k in keys]
        for name in (
            "payment_fees",
            "ad_spend",
            "ad_expenses",
            "variable_expenses",
            "indirect_expenses",
            "shipping_costs",
            "pick_pack",
            "return_costs",
        ):
            amount = getattr(level, name)
            if amount is None:  # unknown store-level cost stays unknown on every row
                for k in keys:
                    setattr(rows[k], name, None)
                continue
            if not amount:
                continue
            parts = calcs.allocate(amount, weights, ALLOCATION_QUANTUM)
            if not parts:
                setattr(unallocated, name, getattr(unallocated, name) + amount)
                unallocated.flags |= level.flags
            for k, part in zip(keys, parts, strict=False):
                setattr(rows[k], name, getattr(rows[k], name) + part)
                rows[k].flags |= level.flags
        if level.unclassified_fees or level.other_fees:
            unallocated.unclassified_fees += level.unclassified_fees
            unallocated.other_fees += level.other_fees
            unallocated.flags |= level.flags
    merged: dict[tuple, Components] = defaultdict(Components)
    merged_orders: dict[tuple, int] = defaultdict(int)
    for (gkey, store_id), comp in rows.items():
        merged[gkey] = merged[gkey] + comp
        merged_orders[gkey] += orders[(gkey, store_id)]
    out = []
    for (key, label), comp in merged.items():
        info = book.labels.get(UUID(key)) if group_by == "sku" and key != "unmapped" else None
        out.append(
            {
                "key": key,
                "label": label
                or (info["title"] if info else ("Unmapped SKU" if group_by == "sku" else key)),
                "sku": info["sku"] if info else None,
                "components": comp,
                "orders": merged_orders[(key, label)],
            }
        )
    out.sort(key=lambda r: pnl.sales(r["components"]), reverse=True)
    if any(
        (
            unallocated.payment_fees,
            unallocated.ad_spend,
            unallocated.ad_expenses,
            unallocated.variable_expenses,
            unallocated.indirect_expenses,
            unallocated.unclassified_fees,
            unallocated.other_fees,
            unallocated.shipping_costs,
            unallocated.pick_pack,
            unallocated.return_costs,
        )
    ):
        out.append(
            {
                "key": "unallocated",
                "label": "Unallocated (account level)",
                "sku": None,
                "components": unallocated,
                "orders": 0,
            }
        )
    return out
