"""Request models of the costing context. Money and rates arrive as strings (never floats) and
are converted to Decimal in the service layer.

Three class names also exist in other contexts, so FastAPI names their OpenAPI schemas by
module (`app__costing__api__routes__RuleBody`, ...). `__module__` pins the pre-split module so
the published OpenAPI document keeps those names."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"  # NUMERIC(18,4), non-negative unit cost
CURRENCY = r"^[A-Z]{3}$"
RATE = r"^(0(\.\d{1,6})?|1(\.0{1,6})?)$"  # fraction 0..1 (§3.1 rates)
SIGNED = r"^-?\d{1,14}(\.\d{1,4})?$"
UNITS = r"^\d{1,10}(\.\d{1,4})?$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- products and cost batches -------------------------------------------------------------
class BatchBody(Strict):
    receipt_date: date
    unit_cost: str = Field(pattern=AMOUNT)
    currency: str = Field(pattern=CURRENCY)
    store_id: UUID | None = None
    comment: str | None = Field(default=None, max_length=500)


class ProductPatch(Strict):
    """Hide / show a product (SCR-020): a display filter, totals are unchanged."""

    revision: int
    hidden: bool


class SkuMapBody(Strict):
    """Map an unmatched channel SKU of a store to a product (spec §4.2, never guessed)."""

    store_id: UUID
    channel_sku: str = Field(min_length=1, max_length=200, pattern=r"\S")  # not blank
    variant_id: UUID


class MergeBody(Strict):
    """Merge a duplicate variant into this target (owner decision 2026-12-17; CALC-087)."""

    to_variant_id: UUID


class BatchPatch(Strict):
    revision: int
    receipt_date: date | None = None
    unit_cost: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    comment: str | None = Field(default=None, max_length=500)


class Element(Strict):
    element: Literal["purchase", "freight", "duty", "insurance", "inbound", "other"]
    amount: str = Field(pattern=SIGNED)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    element_date: date
    final: bool = False
    note: str | None = Field(default=None, max_length=200)


class Elements(Strict):
    revision: int
    units_received: str = Field(pattern=UNITS)
    duty_policy: Literal["in_cogs", "expense"] = "in_cogs"
    elements: list[Element] = Field(max_length=50)


class Component(Strict):
    variant_id: UUID
    units: str = Field(pattern=UNITS)


class Bundle(Strict):
    components: list[Component] = Field(max_length=30)


class ImportBody(Strict):
    __module__ = "app.costing.api.costs"  # OpenAPI schema name, see module docstring
    mode: Literal["validate_only", "commit"]
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)


class FeedBody(Strict):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=9, max_length=500, pattern=r"^https://")
    active: bool = True


class FeedPatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=80)
    url: str | None = Field(default=None, min_length=9, max_length=500, pattern=r"^https://")
    active: bool | None = None


# ---- fee taxonomy and expenses -------------------------------------------------------------
class TaxonomyPatch(Strict):
    revision: int
    pnl_line: str


class ExpenseBody(Strict):
    kind: str
    name: str = Field(min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=60)
    store_id: UUID | None = None
    amount: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    frequency: str | None = None
    calc_basis: str | None = None
    rate: str | None = Field(default=None, pattern=RATE)
    show_under_advertising: bool = False
    starts_on: date
    ends_on: date | None = None


class ExpensePatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=60)
    store_id: UUID | None = None
    amount: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    frequency: str | None = None
    calc_basis: str | None = None
    rate: str | None = Field(default=None, pattern=RATE)
    show_under_advertising: bool | None = None
    starts_on: date | None = None
    ends_on: date | None = None


# ---- fulfilment profiles, store settings, payment-fee rules --------------------------------
class ProfileBody(Strict):
    kind: str
    name: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    variant_id: UUID | None = None
    currency: str = Field(pattern=CURRENCY)
    cost_per_unit: str | None = Field(default=None, pattern=AMOUNT)
    per_order: str | None = Field(default=None, pattern=AMOUNT)
    per_item: str | None = Field(default=None, pattern=AMOUNT)
    first_x: int | None = Field(default=None, ge=1, le=10000)
    first_x_rate: str | None = Field(default=None, pattern=AMOUNT)
    starts_on: date
    ends_on: date | None = None


class ProfilePatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    cost_per_unit: str | None = Field(default=None, pattern=AMOUNT)
    per_order: str | None = Field(default=None, pattern=AMOUNT)
    per_item: str | None = Field(default=None, pattern=AMOUNT)
    first_x: int | None = Field(default=None, ge=1, le=10000)
    first_x_rate: str | None = Field(default=None, pattern=AMOUNT)
    starts_on: date | None = None
    ends_on: date | None = None


class PolicyPatch(Strict):
    revision: int
    shipping_policy: str


class RefundSettings(Strict):
    revision: int
    refund_booking: Literal["refund_date", "order_date"]
    refunded_cogs_policy: Literal["only_restocked", "zero_for_all"]
    pending_returns_unsellable: bool = True


class RuleBody(Strict):
    __module__ = "app.costing.api.routes"  # OpenAPI schema name, see module docstring
    name: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    payment_method: str = "any"
    gateway: str | None = Field(default=None, max_length=60)  # lower-case code; None = any
    mode: str = "rule"
    platform_pct: str = Field(default="0", pattern=RATE)
    gateway_pct: str = Field(default="0", pattern=RATE)
    fixed_fee: str = Field(default="0", pattern=AMOUNT)
    currency: str = Field(pattern=CURRENCY)
    starts_on: date
    ends_on: date | None = None


class RulePatch(Strict):
    __module__ = "app.costing.api.routes"  # OpenAPI schema name, see module docstring
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    payment_method: str | None = None
    gateway: str | None = Field(default=None, max_length=60)
    mode: str | None = None
    platform_pct: str | None = Field(default=None, pattern=RATE)
    gateway_pct: str | None = Field(default=None, pattern=RATE)
    fixed_fee: str | None = Field(default=None, pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=CURRENCY)
    starts_on: date | None = None
    ends_on: date | None = None


# ---- order inclusion rules and return cost profiles ----------------------------------------
class InclusionBody(Strict):
    rule_type: str
    value: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    retain_costs: bool = True
    treat_as_rto: bool = False


class InclusionPatch(Strict):
    revision: int
    retain_costs: bool | None = None
    treat_as_rto: bool | None = None


class Surcharge(Strict):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    amount: str = Field(pattern=AMOUNT)


class ReturnBody(Strict):
    name: str = Field(min_length=1, max_length=120)
    store_id: UUID | None = None
    currency: str = Field(pattern=CURRENCY)
    return_ship_per_item: str = Field(default="0", pattern=AMOUNT)
    proc_per_package: str = Field(default="0", pattern=AMOUNT)
    proc_per_item: str = Field(default="0", pattern=AMOUNT)
    starts_on: date
    ends_on: date | None = None
    surcharges: list[Surcharge] = Field(default_factory=list, max_length=250)


class ReturnPatch(Strict):
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    return_ship_per_item: str | None = Field(default=None, pattern=AMOUNT)
    proc_per_package: str | None = Field(default=None, pattern=AMOUNT)
    proc_per_item: str | None = Field(default=None, pattern=AMOUNT)
    starts_on: date | None = None
    ends_on: date | None = None
