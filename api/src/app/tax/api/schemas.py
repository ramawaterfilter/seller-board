"""Request models of the tax context. Rates and amounts arrive as strings (never floats) and
become Decimal in the service layer."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.platform.http.records import AMOUNT

RATE = r"^(0(\.\d{1,6})?|1(\.0{1,6})?)$"
Regime = Literal["VAT_SELLER", "GST_SELLER", "CONSUMPTION_TAX", "SALES_TAX_MF", "MF_VAT"]


class RateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hsn_code: str = Field(pattern=r"^[0-9]{4}([0-9]{2}){0,2}$")
    description: str | None = Field(default=None, max_length=200)
    gst_rate: str = Field(pattern=RATE)
    effective_from: date
    effective_to: date | None = None
    source_note: str = Field(min_length=1, max_length=300)


class VatRateBody(BaseModel):
    """CC-002: one VAT rate per legal entity and tax code, effective-dated, maker != checker."""

    model_config = ConfigDict(extra="forbid")
    legal_entity_id: UUID
    code: str = Field(pattern=r"^[A-Z0-9_]{1,16}$")
    description: str | None = Field(default=None, max_length=200)
    rate: str = Field(pattern=RATE)
    effective_from: date
    effective_to: date | None = None
    source_note: str = Field(min_length=1, max_length=300)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


class SettingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int | None = None
    state_code: str | None = Field(default=None, pattern=r"^[0-9]{2}$")
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    aato_cr: str | None = Field(default=None, pattern=r"^\d{1,8}(\.\d{1,4})?$")
    udyam_registered: bool | None = None
    irn_required_aato_cr: str | None = Field(default=None, pattern=r"^\d{1,8}(\.\d{1,4})?$")
    irn_late_aato_cr: str | None = Field(default=None, pattern=r"^\d{1,8}(\.\d{1,4})?$")
    irn_report_days: int | None = Field(default=None, ge=1, le=365)
    ewb_threshold: str | None = Field(default=None, pattern=AMOUNT)
    tds_194q_rate: str | None = Field(default=None, pattern=RATE)
    tds_threshold: str | None = Field(default=None, pattern=AMOUNT)
    msme_payment_days: int | None = Field(default=None, ge=1, le=365)
    export_realisation_months: int | None = Field(default=None, ge=1, le=36)
    tax_regime: Regime | None = None
    vat_number: str | None = Field(default=None, min_length=1, max_length=20)


class LutBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legal_entity_id: UUID
    lut_ref: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9/._-]+$")
    valid_from: date
    valid_to: date


class SeriesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legal_entity_id: UUID
    fy: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    doc_type: Literal["invoice", "credit_note", "export_invoice"]
    prefix: str = Field(default="", max_length=15, pattern=r"^[A-Za-z0-9/-]*$")
    pad_width: int = Field(default=5, ge=1, le=10)
    numbering_mode: Literal["external", "internal"] = "external"
