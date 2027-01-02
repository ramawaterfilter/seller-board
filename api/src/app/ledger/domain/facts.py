"""Ledger facts (spec §3.2 ledger, §4.2 normalization rules). Pure: no framework imports.

A fact is what a normalizer produces from one raw payload. `to_body` / `from_body` are the
lossless canonical JSON form kept in ing.raw_payload; `from_body` is therefore also the
normalizer for synthetic demo payloads, so the ledger can be replayed from raw.
Money is Decimal + ISO currency; signs follow §4.2 (revenue positive, fees negative).
"""

import re
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal

CURRENCY = re.compile(r"^[A-Z]{3}$")
ZERO = Decimal("0")


def _money(value, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal")
    if value.as_tuple().exponent < -4:  # NUMERIC(18,4) storage
        raise ValueError(f"{name} has more than 4 decimal places")


def _currency(value: str) -> None:
    if not isinstance(value, str) or not CURRENCY.fullmatch(value):
        raise ValueError("currency must be an ISO 4217 code")


def _aware(value, name: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")


@dataclass(frozen=True)
class OrderLine:
    external_line_id: str
    channel_sku: str
    qty: int
    item_price: Decimal  # line amount as charged (incl. tax where the market is tax-inclusive)
    item_tax: Decimal = ZERO
    promo_discount: Decimal = ZERO
    shipping_price: Decimal = ZERO
    shipping_tax: Decimal = ZERO

    def __post_init__(self):
        if self.qty < 0:
            raise ValueError("qty must not be negative")
        for name in ("item_price", "item_tax", "promo_discount", "shipping_price", "shipping_tax"):
            _money(getattr(self, name), name)


@dataclass(frozen=True)
class Order:
    external_order_id: str
    status: str
    order_ts: datetime
    currency: str
    lines: tuple[OrderLine, ...]
    order_total: Decimal
    payment_method: str = "prepaid"
    sales_channel_detail: str | None = None
    customer_id: str | None = None  # hashed identity only; never name, e-mail or address (§4.2)
    ship_country: str | None = None
    ship_region: str | None = None
    tags: tuple[str, ...] = ()  # channel order tags, used by inclusion rules (CALC-090)
    order_name: str | None = None  # the name people use (Shopify #1001); display only
    payment_gateway: str | None = None  # lower-case gateway code (paypal, ...); CALC-022 rules

    def __post_init__(self):
        _aware(self.order_ts, "order_ts")
        _currency(self.currency)
        _money(self.order_total, "order_total")
        if not self.lines:
            raise ValueError("an order needs at least one line")
        if self.payment_method not in ("prepaid", "cod", "unknown"):
            raise ValueError("payment_method must be prepaid, cod or unknown")

    @property
    def subtotal(self) -> Decimal:
        return sum((line.item_price for line in self.lines), ZERO)

    @property
    def tax_total(self) -> Decimal:
        return sum((line.item_tax + line.shipping_tax for line in self.lines), ZERO)

    @property
    def shipping_total(self) -> Decimal:
        return sum((line.shipping_price for line in self.lines), ZERO)

    @property
    def discount_total(self) -> Decimal:
        return sum((line.promo_discount for line in self.lines), ZERO)


@dataclass(frozen=True)
class Refund:
    external_refund_id: str
    external_order_id: str
    external_line_id: str | None
    posted_ts: datetime
    qty: int
    refunded_amount: Decimal  # product portion refunded, same tax basis as the line's item_price
    currency: str
    refunded_tax: Decimal = ZERO
    refunded_shipping: Decimal = ZERO
    reason: str | None = None
    return_condition: str = "UNKNOWN"

    def __post_init__(self):
        _aware(self.posted_ts, "posted_ts")
        _currency(self.currency)
        for name in ("refunded_amount", "refunded_tax", "refunded_shipping"):
            _money(getattr(self, name), name)
        if self.return_condition not in ("SELLABLE", "UNSELLABLE", "PENDING", "UNKNOWN"):
            raise ValueError("invalid return_condition")


@dataclass(frozen=True)
class Fee:
    external_event_id: str
    external_order_id: str | None
    event_group: str
    fee_code: str  # provider code verbatim; unknown codes stay in totals (GV-011)
    posted_ts: datetime
    amount: Decimal  # cost negative, reversal positive (§4.2)
    currency: str
    tax_amount: Decimal | None = None

    def __post_init__(self):
        _aware(self.posted_ts, "posted_ts")
        _currency(self.currency)
        _money(self.amount, "amount")
        if self.tax_amount is not None:
            _money(self.tax_amount, "tax_amount")


@dataclass(frozen=True)
class SpendDay:
    platform: str
    external_account_id: str
    day: date  # as reported in the ad-account timezone
    spend: Decimal  # spend only (marketing omitted v0.3)
    currency: str
    source: str = "csv_upload"  # csv_upload = ESTIMATE, superseded by api rows

    def __post_init__(self):
        _currency(self.currency)
        _money(self.spend, "spend")
        if self.spend < 0:
            raise ValueError("spend must not be negative")
        if self.source not in ("api", "csv_upload"):
            raise ValueError("source must be api or csv_upload")


KINDS: dict[str, type] = {"order": Order, "refund": Refund, "fee": Fee, "spend_day": SpendDay}
_NESTED = {"lines": OrderLine}


def _dump(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, tuple):
        return [to_body(item) if is_dataclass(item) else item for item in value]
    return value


def to_body(fact) -> dict:
    """Canonical JSON body (strings for money and times, never JSON numbers for money)."""
    return {f.name: _dump(getattr(fact, f.name)) for f in fields(fact)}


def from_body(kind: str, body: dict):
    """Rebuild a fact from its canonical body: the synthetic-source normalizer."""
    cls = KINDS[kind]
    return _load(cls, body)


def _load(cls, body: dict):
    values = {}
    for f in fields(cls):
        if f.name not in body:
            continue
        raw = body[f.name]
        kind = f.type if isinstance(f.type, str) else getattr(f.type, "__name__", str(f.type))
        if f.name in _NESTED:
            values[f.name] = tuple(_load(_NESTED[f.name], item) for item in raw)
        elif raw is None:
            values[f.name] = None
        elif isinstance(raw, list):
            values[f.name] = tuple(raw)
        elif "Decimal" in kind:
            values[f.name] = Decimal(raw)
        elif "datetime" in kind:
            values[f.name] = datetime.fromisoformat(raw)
        elif kind == "date":
            values[f.name] = date.fromisoformat(raw)
        else:
            values[f.name] = raw
    return cls(**values)


def external_id(kind: str, fact) -> str:
    """Natural key of a fact within its store, used for raw lineage."""
    return {
        "order": lambda f: f.external_order_id,
        "refund": lambda f: f.external_refund_id,
        "fee": lambda f: f.external_event_id,
        "spend_day": lambda f: f"{f.platform}:{f.external_account_id}:{f.day.isoformat()}",
    }[kind](fact)
