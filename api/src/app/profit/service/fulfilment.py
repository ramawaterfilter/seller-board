"""Per-order cost cells of the book: courier actuals (CALC-105), shipping / pick & pack /
payment-fee estimates (CALC-020 / CALC-021 / CALC-022) and return costs (CALC-077, CALC-104).
Estimates are replaced by actuals per component, never both."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.profit.domain import calcs
from app.profit.domain.pnl import Components
from app.profit.repo import fees as fees_read
from app.profit.repo import read
from app.profit.service.cells import ZERO, Book, Cell, detail_of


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


def presence(rows) -> dict:
    """Courier actuals in all history, per store and kind. A line shows when any store in the book
    has actuals; an order is 'without courier charges' (COURIER_PARTIAL) only when its own store
    has them, so the flag does not depend on which other stores are in view."""
    stores: dict = {}
    for r in rows:
        mine = stores.setdefault(r["store_id"], {"shipping": False, "returns": False})
        mine["shipping"] |= bool(r["shipping"])
        mine["returns"] |= bool(r["returns"])
    return {
        "shipping": any(s["shipping"] for s in stores.values()),
        "returns": any(s["returns"] for s in stores.values()),
        "stores": stores,
    }


def _has(present: dict, store_id, kind: str) -> bool:
    return present.get("stores", {}).get(store_id, {}).get(kind, False)


def _costs(conn, workspace, ids, start, end, actuals, present, lookups, lines):
    """Defaults for direct callers: per-book reads where build_book passes shared ones."""
    actuals = actuals or {}
    if present is None:  # direct callers: presence from the windowed actuals
        present = presence(
            {
                "store_id": a["store_id"],
                "shipping": bool(a["shipping"]),
                "returns": bool(a["returns"]),
            }
            for a in actuals.values()
        )
    get = lookups.get if lookups else lambda name: getattr(read, name)(conn, workspace)
    lines = lines or (lambda: read.order_cost_lines(conn, workspace, ids, start, end))
    return actuals, present, get, lines


def fee_estimate(rules, store: dict, head: dict, day, convert, c):
    """CALC-022 rule estimate for one order (store-specific, then gateway-specific, then
    method-specific rules first, the latest start wins); None when no rule applies or the rule
    is 'Auto' (PAYMENT_FEE_PENDING: waits for the actual fee). A rule naming a gateway applies
    only to orders paid through it, so a PayPal order never takes the Shopify Payments rule."""
    gateway = head.get("payment_gateway")
    candidates = [
        r
        for r in rules
        if r["store_id"] in (None, store["id"])
        and r["payment_method"] in ("any", head["payment_method"])
        and r.get("gateway") in (None, gateway)
        and r["starts_on"] <= day
        and (r["ends_on"] is None or r["ends_on"] >= day)
    ]
    if not candidates:
        return None
    rule = max(
        candidates,
        key=lambda r: (
            r["store_id"] is not None,
            r.get("gateway") is not None,
            r["payment_method"] != "any",
            r["starts_on"],
        ),
    )
    if rule["mode"] != "rule":
        c.flags.add("PAYMENT_FEE_PENDING")
        return None
    return calcs.payment_fee_estimate(
        convert(head["order_total"], head["currency"], day, c),
        rule["platform_pct"],
        rule["gateway_pct"],
        convert(rule["fixed_fee"], rule["currency"], day, c),
    )


def add_late_fee_reversals(conn, workspace, book: Book, by_id: dict, ids, start, end, convert,
                           lookups=None):  # fmt: skip
    """REQ-174: an actual payment fee recorded after its order's month closed posts to the first
    open month (fee aggregates); the closed month keeps the estimate, so the posting month also
    reverses that estimate here (same rule, order day and FX as the original). Net: actual once."""
    get = lookups.get if lookups else lambda name: getattr(read, name)(conn, workspace)
    rules = get("payment_fee_rules")
    if not rules:
        return
    for head in fees_read.late_fee_orders(conn, workspace, ids, start, end):
        store = by_id[head["store_id"]]
        c = Components()
        estimate = fee_estimate(rules, store, head, head["order_day"], convert, c)
        if estimate is None:
            continue
        c.payment_fees = estimate  # reversal: the closed month's estimate leaves the totals
        c.flags.discard("PAYMENT_FEE_PENDING")
        detail = detail_of(book, head["order_id"], head["ship_country"], head["ship_region"])
        book.cells.append(Cell(store, head["day"], None, c, detail=detail))


def add_fulfilment(
    conn,
    workspace,
    book: Book,
    by_id: dict,
    ids,
    start: date,
    end: date,
    convert,
    actuals=None,
    present=None,
    lookups=None,
    lines=None,
):
    """WP-13 / WP-35 per-order estimates: shipping (CALC-020, product-specific profile beats
    the latest general one, mixed orders by the store's sum | highest policy), pick & pack
    (CALC-021) and a payment-fee estimate (CALC-022) only where no actual fee exists. A kind
    with profiles but no profile for an order is unknown (None + flag), never zero. A matched
    courier charge replaces the shipping estimate of its order (CALC-105, GV-117)."""
    actuals, present, get, lines = _costs(
        conn, workspace, ids, start, end, actuals, present, lookups, lines
    )
    shipped = {k for k, a in actuals.items() if a["shipping"]}
    profiles = get("fulfilment_profiles")
    rules = get("payment_fee_rules")
    shipping = [p for p in profiles if p["kind"] == "shipping"]
    picking = [p for p in profiles if p["kind"] == "pick_pack"]
    book.configured |= {
        kind
        for kind, items in (("shipping", shipping or present["shipping"]), ("pick_pack", picking))
        if items
    }
    if not (shipping or picking or rules or present["shipping"]):
        return
    orders: dict = defaultdict(list)
    for row in lines():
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
        elif not shipping:  # no profile: shipping is modelled only through courier actuals
            if _has(present, store["id"], "shipping"):  # its store has actuals, it has none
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
            estimate = fee_estimate(rules, store, head, day, convert, c)
            if estimate is not None:
                c.payment_fees = -estimate
                c.flags.add("PAYMENT_FEE_ESTIMATE")
        if estimated:
            c.flags.add("FULFILMENT_ESTIMATE")  # profiles until courier actuals (CALC-105)
        detail = detail_of(book, head["order_id"], head["ship_country"], head["ship_region"])
        book.cells.append(Cell(store, day, None, c, detail=detail))


def add_returns(
    conn,
    workspace,
    book: Book,
    by_id: dict,
    ids,
    start,
    end,
    convert,
    actuals=None,
    present=None,
    lookups=None,
    lines=None,
):
    """CALC-077 return costs per returned order and posted day (return shipping per item,
    processing per package and item, destination-country surcharge) and the CALC-104 RTO
    return leg (return shipping per item on the order day; the forward leg and COD fee stay
    in their own lines). A covered kind with no profile for an order is unknown, never 0.
    Actual courier return / RTO charges replace the estimate for their order (CALC-105) and
    are booked on the order day."""
    actuals, present, get, lines = _costs(
        conn, workspace, ids, start, end, actuals, present, lookups, lines
    )
    returned = {k for k, a in actuals.items() if a["returns"]}
    profiles = get("return_cost_profiles")
    if not (profiles or present["returns"]):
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
        if not profiles:  # courier actuals only: other returns are not modelled
            if _has(present, store["id"], "returns"):  # partial only where its store has some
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
    for row in lines():  # the same read as add_fulfilment's (build_book shares it)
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
