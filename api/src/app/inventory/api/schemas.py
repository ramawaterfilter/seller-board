"""Request models of the inventory context. Amounts arrive as strings (never floats) and become
Decimal in the service layer; units are integers.

`SettingsBody` also exists in another context, so FastAPI names its OpenAPI schema by module
(`app__inventory__api__routes__SettingsBody`). `__module__` pins the pre-split module so the
published OpenAPI document keeps that name."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"


# --- product planning settings (SCR-137) -----------------------------------------------------
class SettingsBody(BaseModel):
    __module__ = "app.inventory.api.routes"  # OpenAPI schema name, see module docstring
    model_config = ConfigDict(extra="forbid")
    revision: int | None = None  # None = first save
    supplier_id: UUID | None = None
    mfg_days: int = Field(default=30, ge=0, le=365)
    ship_days: int = Field(default=10, ge=0, le=365)
    buffer_days: int = Field(default=5, ge=0, le=365)
    target_days: int = Field(default=60, ge=0, le=730)
    safety_stock: int = Field(default=0, ge=0, le=10**7)
    growth_pct: str = Field(default="0", pattern=r"^-?\d{1,2}(\.\d{1,6})?$")
    season: str = Field(default="1", pattern=r"^\d{1,2}(\.\d{1,6})?$")
    weights: list[str] = Field(
        default_factory=lambda: ["0.15", "0.15", "0.30", "0.25", "0.15"], min_length=5, max_length=5
    )
    moq: int | None = Field(default=None, ge=1, le=10**7)
    carton: int | None = Field(default=None, ge=1, le=10**6)
    pipeline_basis: bool = False


# --- suppliers (SCR-062) ---------------------------------------------------------------------
class SupplierBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    mfg_days: int = Field(default=0, ge=0, le=365)
    ship_days: int = Field(default=0, ge=0, le=365)
    payment_terms: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)


class SupplierPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    mfg_days: int | None = Field(default=None, ge=0, le=365)
    ship_days: int | None = Field(default=None, ge=0, le=365)
    payment_terms: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)


# --- purchase orders (SCR-061) and inbound shipments (SCR-063) -------------------------------
class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    variant_id: UUID
    qty: int = Field(ge=1, le=10**7)
    unit_price: str = Field(pattern=AMOUNT)


class OrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str | None = Field(default=None, min_length=1, max_length=40)
    supplier_id: UUID
    warehouse_id: UUID
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    freight: str = Field(default="0", pattern=AMOUNT)
    expected_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    lines: list[Line] = Field(min_length=1, max_length=200)


class OrderPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    status: Literal["ordered", "shipped", "cancelled"] | None = None
    freight: str | None = Field(default=None, pattern=AMOUNT)
    expected_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_id: UUID
    qty: int = Field(ge=1, le=10**7)


class ReceiveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    lines: list[Receipt] = Field(min_length=1, max_length=200)


class CloseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
