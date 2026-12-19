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
    gross = [money(ln.get("originalUnitPriceSet")) * int(ln.get("quantity") or 0) for ln in lines]
    net = [
        money(ln.get("discountedTotalSet")) if ln.get("discountedTotalSet") else g
        for ln, g in zip(lines, gross, strict=True)
    ]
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
                qty=int(ln.get("quantity") or 0),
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
        sales_channel_detail=None,
        order_name=(order.get("name") or "")[:60] or None,
        customer_id=str(uuid5(CUSTOMER_NS, customer)) if customer else None,
        tags=tuple(t for t in order.get("tags") or [] if t),
    )
    refunds = []
    known = {ln["id"] for ln in lines}
    for r in order.get("refunds") or []:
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
