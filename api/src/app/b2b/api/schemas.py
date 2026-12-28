"""Request models of the b2b context. Money, quantities and rates arrive as strings (never
floats) and become Decimal in the service layer.

`ImportBody` and `RuleBody` also exist in other contexts, so FastAPI names their OpenAPI schemas
by module (`app__b2b__api__routes__ImportBody`, ...). `__module__` pins the pre-split module so
the published OpenAPI document keeps those names."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.platform.http.records import AMOUNT

CODE = r"^[A-Z0-9][A-Z0-9-]{0,19}$"
QTY = r"^\d{1,10}(\.\d{1,4})?$"
PCT = r"^(0(\.\d{1,6})?|1(\.0{1,6})?)$"
STATE = r"^[0-9]{2}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CustomerBody(Strict):
    legal_entity_id: UUID
    customer_code: str = Field(pattern=CODE)
    legal_name: str = Field(min_length=1, max_length=160)
    trade_name: str | None = Field(default=None, max_length=160)
    customer_type: Literal["distributor", "dealer", "institution", "intercompany"]
    counterparty_legal_entity_id: UUID | None = None
    gst_registration_type: Literal["regular", "composition", "unregistered", "sez", "overseas"] = (
        "regular"
    )
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    pan: str | None = Field(default=None, pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")
    vat_number: str | None = Field(default=None, min_length=1, max_length=20)  # CC-002
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")  # the customer's trading currency
    state_code: str | None = Field(default=None, pattern=STATE)
    country: str = Field(default="IN", pattern=r"^[A-Z]{2}$")
    place_of_supply_default: str | None = Field(default=None, pattern=STATE)
    credit_terms_days: int = Field(default=30, ge=0, le=365)
    credit_limit: str | None = Field(default=None, pattern=AMOUNT)
    salesperson_id: UUID | None = None
    territory_id: UUID | None = None
    msme_registered: bool = False
    tds_194q_deductor: bool = False
    price_list_id: UUID | None = None
    status: Literal["active", "on_hold", "archived"] = "active"


class CustomerPatch(CustomerBody):
    """Partial update: only the fields sent change (the selling entity never changes)."""

    revision: int
    legal_entity_id: UUID | None = None
    customer_code: str | None = Field(default=None, pattern=CODE)
    legal_name: str | None = Field(default=None, min_length=1, max_length=160)
    customer_type: Literal["distributor", "dealer", "institution", "intercompany"] | None = None


class NamedBody(Strict):
    legal_entity_id: UUID
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=1, max_length=80)
    territory_id: UUID | None = None


class PriceItemBody(Strict):
    variant_id: UUID
    min_qty: str = Field(default="1", pattern=QTY)
    list_price: str = Field(pattern=AMOUNT)
    max_disc_pct: str | None = Field(default=None, pattern=PCT)
    valid_from: date | None = None  # defaults to the list's valid_from
    valid_to: date | None = None


class PriceListBody(Strict):
    """F-M01 price list: ex-GST list prices per product and minimum quantity (tiers)."""

    legal_entity_id: UUID
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=1, max_length=80)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    tax_inclusive: bool = False  # accepted only as false: B2B list prices are ex-GST
    valid_from: date
    valid_to: date | None = None
    items: list[PriceItemBody] = Field(default_factory=list, max_length=500)


class PriceListUpdate(PriceListBody):
    """Replaces the header and the items (the selling entity never changes)."""

    revision: int
    legal_entity_id: UUID | None = None


class TdsCertificateBody(Strict):
    """F-M05: one TDS certificate per customer x Indian FY quarter (Apr-Jun = Q1)."""

    customer_id: UUID
    fy: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}$")
    quarter: int = Field(ge=1, le=4)
    certificate_no: str = Field(pattern=r"^[A-Za-z0-9/-]{1,40}$")
    certificate_date: date
    amount: str = Field(pattern=AMOUNT)


class PriceListImportBody(Strict):
    """REQ-106 price-list CSV for one selling entity: validate_only, then commit."""

    legal_entity_id: UUID
    mode: Literal["validate_only", "commit"]
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)


class LineBody(Strict):
    variant_id: UUID
    hsn: str | None = Field(default=None, pattern=r"^[0-9]{4}([0-9]{2}){0,2}$")  # GST entities
    tax_code: str | None = Field(default=None, pattern=r"^[A-Z0-9_]{1,16}$")  # VAT (CC-002)
    qty: str = Field(pattern=QTY)
    list_price: str | None = Field(default=None, pattern=AMOUNT)  # None: customer's price list
    disc_pct: str = Field(default="0", pattern=PCT)
    warehouse_id: UUID
    foc: bool = False
    description: str | None = Field(default=None, max_length=200)


class InvoiceBody(Strict):
    customer_id: UUID
    doc_date: date
    place_of_supply: str | None = Field(default=None, pattern=STATE)
    export_mode: Literal["sez_lut", "sez_igst", "export_lut", "export_igst"] | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    fx_rate: str | None = Field(default=None, pattern=r"^\d{1,10}(\.\d{1,10})?$")
    invoice_discount: str = Field(default="0", pattern=AMOUNT)
    freight_charged: str = Field(default="0", pattern=AMOUNT)
    freight_borne: str = Field(default="0", pattern=AMOUNT)
    external_ref_type: (
        Literal[
            "customer_po", "shopify_draft_order", "amazon_business_order", "legacy_invoice", "other"
        ]
        | None
    ) = None
    external_ref: str | None = Field(default=None, max_length=60, pattern=r"^[A-Za-z0-9/_. -]+$")
    notes: str | None = Field(default=None, max_length=500)
    # Required (422 DISCOUNT_REASON_REQUIRED) when a line discount exceeds the list's max_disc_pct.
    discount_reason: str | None = Field(default=None, max_length=300)
    lines: list[LineBody] = Field(min_length=1, max_length=200)


class InvoiceUpdate(InvoiceBody):
    revision: int


class Revision(Strict):
    revision: int


class PostBody(Strict):
    revision: int
    doc_no: str | None = Field(default=None, max_length=40)


class ReasonBody(Strict):
    revision: int
    reason: str = Field(min_length=3, max_length=300)
    credit_note_id: UUID | None = None


class RefsBody(Strict):
    revision: int
    irn: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    irn_ack_date: date | None = None
    ewb_no: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    ewb_date: date | None = None
    shipping_bill_no: str | None = Field(default=None, pattern=r"^[A-Za-z0-9/-]{1,20}$")
    shipping_bill_date: date | None = None
    port_code: str | None = Field(default=None, pattern=r"^[A-Z0-9]{3,10}$")


class CnLine(Strict):
    invoice_line_id: UUID
    qty: str = Field(default="0", pattern=QTY)
    taxable: str | None = Field(default=None, pattern=AMOUNT)


class CreditNoteBody(Strict):
    invoice_id: UUID
    doc_date: date
    reason: Literal[
        "sales_return",
        "price_adjustment",
        "post_sale_discount",
        "scheme_rebate",
        "deficiency",
        "invoice_cancellation",
        "other",
    ]
    reason_note: str | None = Field(default=None, max_length=300)
    gst_adjusted: bool = True
    restock: bool = False
    lines: list[CnLine] = Field(default_factory=list, max_length=200)


class ImportBody(Strict):
    __module__ = "app.b2b.api.routes"  # OpenAPI schema name, see module docstring
    mode: Literal["validate_only", "commit"]
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)
    # CC-002: the dealer sheet needs the selling entity; defaults fill columns the sheet lacks.
    # legal_entity_id also narrows template customers to that entity.
    legal_entity_id: UUID | None = None
    warehouse_code: str | None = Field(default=None, max_length=20)
    tax_code: str | None = Field(default=None, pattern=r"^[A-Z0-9_]{1,16}$")


class AllocationBody(Strict):
    invoice_id: UUID
    amount: str = Field(default="0", pattern=AMOUNT)
    tds: str = Field(default="0", pattern=AMOUNT)
    bank_charges: str = Field(default="0", pattern=AMOUNT)


class ReceiptBody(Strict):
    customer_id: UUID
    receipt_date: date
    mode: Literal["bank_transfer", "cheque", "upi", "card", "cash", "other"]
    bank_ref: str | None = Field(default=None, max_length=60)
    amount_received: str = Field(pattern=AMOUNT)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")  # None: the customer's
    # rate to the entity's base currency; required unless they are the same (CALC-099)
    fx_rate: str | None = Field(default=None, pattern=r"^\d{1,10}(\.\d{1,10})?$")
    tds_withheld: str = Field(default="0", pattern=AMOUNT)
    tds_section: str | None = Field(default=None, max_length=20)
    bank_charges: str = Field(default="0", pattern=AMOUNT)
    allocations: list[AllocationBody] = Field(default_factory=list, max_length=200)


class ReverseBody(Strict):
    reason: str = Field(min_length=3, max_length=300)


class PolicyBody(Strict):
    revision: int | None = None
    dso_window_days: int = Field(default=90, ge=1, le=730)
    ecl_matrix: dict[Literal["0-30", "31-45", "46-60", "61-90", ">90"], str]
    stock_deduction: bool = False


class RuleBody(Strict):
    __module__ = "app.b2b.api.routes"  # OpenAPI schema name, see module docstring
    legal_entity_id: UUID
    salesperson_id: UUID | None = None
    basis: Literal["invoiced", "collected"]
    rate: str = Field(pattern=PCT)
    valid_from: date
    valid_to: date | None = None
