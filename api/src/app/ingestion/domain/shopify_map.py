"""Pure Shopify raw -> ledger fact mapping (WP-12; spec §4.2; CON-05 approved fields only).

Inputs are the allow-listed raw bodies written by ingestion.service.shopify.safe_record (shop
money as 4-dp strings). Rules:
- line item_price = original unit price x quantity, as charged (tax-inclusive or exclusive per the
  shop; the store's tax_basis says which); line discount = item_price - discounted total; the
  order-level discount beyond line discounts is allocated by discounted line value (CALC-023).
- shipping and its tax sit on the first line (order-level amounts); tax per line from line
  tax lines, any remaining order tax goes with shipping.
- cancelled orders keep their lines (status 'cancelled'; inclusion rules decide at projection).
- refunds: one row per refund line (subtotal and tax); the refund total beyond its lines is a
  shipping / order-level refund row.
- payment method from transaction gateways: cash-on-delivery names -> cod.
Unknowns stay unknown: sales channel (DISC-29) and ship-to region (customer address is Level 2,
not requested) are None; nothing is guessed."""

import re
from datetime import datetime
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from app.ledger.domain.facts import Order, OrderLine, Refund

ZERO = Decimal(0)
COD = re.compile(r"\b(cod|cash on delivery|cash_on_delivery)\b", re.IGNORECASE)
CUSTOMER_NS = uuid5(NAMESPACE_URL, "rci:shopify:customer")


def money(obj) -> Decimal:
    return Decimal(obj["shopMoney"]["amount"]) if obj else ZERO


def _ts(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp missing")
    out = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if out.utcoffset() is None:
        raise ValueError("timestamp without offset")
    return out


def _allocate(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    total = sum(weights, ZERO)
    if amount == 0 or total == 0:
        return [ZERO] * len(weights)
    parts = [(amount * w / total).quantize(Decimal("0.0001")) for w in weights]
    parts[max(range(len(weights)), key=lambda i: weights[i])] += amount - sum(parts, ZERO)
    return parts


def payment_method(transactions: list[dict]) -> str:
    gateways = [t.get("gateway") or "" for t in transactions]
    if any(COD.search(g) for g in gateways):
        return "cod"
    return "prepaid" if any(t.get("status") == "SUCCESS" for t in transactions) else "unknown"


def gateway_of(transactions: list[dict]) -> str | None:
    """The gateway of the first successful transaction (lower case, 60 chars), for
    gateway-specific payment-fee rules (CALC-022); None when none succeeded."""
    for t in transactions:
        if t.get("status") == "SUCCESS" and t.get("gateway"):
            return str(t["gateway"]).strip().lower()[:60] or None
    return None


def map_order(
    order: dict, lines: list[dict], tax_inclusive: bool = True
) -> tuple[Order, list[Refund], set[str]]:
    """One Shopify order (latest raw) and its latest line raws -> ledger facts and flags.
    `tax_inclusive` is the store's tax basis: refund line subtotals then already contain tax."""
    flags: set[str] = set()
    currency = (
        order.get("currencyCode")
        or (order.get("totalPriceSet") or order["currentTotalPriceSet"])["shopMoney"][
            "currencyCode"
        ]
    )
    lines = sorted(lines, key=lambda line: line["id"])
    if not lines:
        raise ValueError("order without lines")
    raw_refunds = [r for r in order.get("refunds") or [] if r.get("createdAt")]
    if len(raw_refunds) < len(order.get("refunds") or []):
        flags.add("REFUND_DATE_MISSING")  # a refund without a timestamp is reported, not dated
    # The orders query reads at most 5 refunds and 10 transactions per order (CON-05 cost cap):
    # a refund beyond the cap shows as the order's refunded total exceeding its refunds.
    if order.get("totalRefundedSet") is not None and money(order["totalRefundedSet"]) != sum(
        (money(r.get("totalRefundedSet")) for r in order.get("refunds") or []), ZERO
    ):
        flags.add("REFUND_TOTAL_MISMATCH")
    if len(order.get("transactions") or []) >= 10:
        flags.add("TRANSACTIONS_AT_CAP")
    refunded_qty: dict = {}
    for r in order.get("refunds") or []:  # every refund counts here, dated or not
        for li in r.get("refundLineItems") or []:
            line_id = (li.get("lineItem") or {}).get("id")
            refunded_qty[line_id] = refunded_qty.get(line_id, 0) + int(li.get("quantity") or 0)

    def sold(ln) -> int:
        """Units still on the order: Shopify's `quantity` keeps removed and refunded units and
        `currentQuantity` drops both, so removed = ordered - current - refunded. Refunded units
        stay in qty (the refund rows deduct them); removed units never shipped and leave."""
        ordered = int(ln.get("quantity") or 0)
        current = ln.get("currentQuantity")
        if current is None or "REFUND_TOTAL_MISMATCH" in flags:
            return ordered  # old raw, or refunds beyond the cap: removed units cannot be told
        removed = max(0, ordered - int(current) - refunded_qty.get(ln["id"], 0))
        if removed:
            flags.add("LINE_UNITS_REMOVED")
        return ordered - removed

    qty = [sold(ln) for ln in lines]
    gross = [money(ln.get("originalUnitPriceSet")) * q for ln, q in zip(lines, qty, strict=True)]

    def discounted(ln, q, g) -> Decimal:
        if not ln.get("discountedTotalSet"):
            return g
        total, ordered = money(ln["discountedTotalSet"]), int(ln.get("quantity") or 0)
        if q == ordered or ordered == 0:
            return total if ordered else g
        return (total * q / ordered).quantize(Decimal("0.0001"))  # per-unit share of the line

    net = [discounted(ln, q, g) for ln, q, g in zip(lines, qty, gross, strict=True)]
    line_disc = [g - n for g, n in zip(gross, net, strict=True)]
    order_disc = money(order.get("currentTotalDiscountsSet")) - sum(line_disc, ZERO)
    if order_disc < 0:  # rounding or a restated discount: never negative
        flags.add("DISCOUNT_RESTATED")
        order_disc = ZERO
    extra = _allocate(order_disc, net)
    line_tax = [sum((money(t["priceSet"]) for t in ln.get("taxLines") or []), ZERO) for ln in lines]
    shipping = money(order.get("totalShippingPriceSet"))
    shipping_tax = money(order.get("totalTaxSet")) - sum(line_tax, ZERO)
    if shipping_tax < 0:
        flags.add("TAX_LINES_EXCEED_TOTAL")
        line_tax[0] += shipping_tax
        shipping_tax = ZERO
    out_lines = []
    for i, ln in enumerate(lines):
        # SKU, else the variant id, else a custom item's name (staff type a product code there;
        # one SKU map then covers every order with it), else the line id
        sku = (
            ln.get("sku") or (ln.get("variant") or {}).get("id") or ln.get("customName") or ln["id"]
        )
        if not ln.get("sku"):
            flags.add("SKU_MISSING")
        out_lines.append(
            OrderLine(
                external_line_id=ln["id"],
                channel_sku=sku,
                qty=qty[i],
                item_price=gross[i],
                item_tax=line_tax[i],
                promo_discount=line_disc[i] + extra[i],
                shipping_price=shipping if i == 0 else ZERO,
                shipping_tax=shipping_tax if i == 0 else ZERO,
            )
        )
    status = (
        "cancelled"
        if order.get("cancelledAt")
        else (order.get("displayFinancialStatus") or "unknown").lower()
    )
    customer = order.get("customerHash")
    fact = Order(
        external_order_id=order["id"],
        status=status,
        order_ts=_ts(order["createdAt"]),
        currency=currency,
        lines=tuple(out_lines),
        order_total=money(order.get("totalPriceSet") or order.get("currentTotalPriceSet")),
        payment_method=payment_method(order.get("transactions") or []),
        payment_gateway=gateway_of(order.get("transactions") or []),
        sales_channel_detail=None,
        order_name=(order.get("name") or "")[:60] or None,
        customer_id=str(uuid5(CUSTOMER_NS, customer)) if customer else None,
        tags=tuple(t for t in order.get("tags") or [] if t),
    )
    refunds = []
    known = {ln["id"] for ln in lines}
    for r in raw_refunds:
        if r.get("truncated"):
            flags.add("REFUND_LINES_TRUNCATED")
        posted = _ts(r["createdAt"])
        covered = ZERO
        for k, li in enumerate(r.get("refundLineItems") or []):
            line_id = (li.get("lineItem") or {}).get("id")
            amount, tax = money(li.get("subtotalSet")), money(li.get("totalTaxSet"))
            covered += amount if tax_inclusive else amount + tax
            restock = (li.get("restockType") or "").upper()
            refunds.append(
                Refund(
                    external_refund_id=f"{r['id']}#{k}",
                    external_order_id=order["id"],
                    external_line_id=line_id if line_id in known else None,
                    posted_ts=posted,
                    qty=int(li.get("quantity") or 0),
                    refunded_amount=amount,
                    currency=currency,
                    refunded_tax=tax,
                    return_condition="SELLABLE"
                    if restock == "RETURN"
                    else "UNSELLABLE"
                    if restock == "NO_RESTOCK"
                    else "UNKNOWN",
                )
            )
        rest = money(r.get("totalRefundedSet")) - covered
        if rest > 0:  # shipping or an order-level amount refunded without a line
            refunds.append(
                Refund(
                    external_refund_id=f"{r['id']}#order",
                    external_order_id=order["id"],
                    external_line_id=None,
                    posted_ts=posted,
                    qty=0,
                    refunded_amount=ZERO,
                    currency=currency,
                    refunded_shipping=rest,
                )
            )
    return fact, refunds, flags
