"""Request models of the ingestion context. `ImportBody` also exists in other contexts, so
FastAPI names its OpenAPI schema by module (`app__ingestion__api__courier__ImportBody`);
`__module__` pins the pre-split module so the published OpenAPI document keeps that name."""

from typing import Literal
from uuid import UUID

from app.ingestion.service.registry import connector
from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---- Shopify connections (CON-05) -----------------------------------------------------------
class CreateConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shop_domain: str = Field(max_length=80)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    auth_mode: Literal["client_credentials", "offline_token"]

    @field_validator("shop_domain")
    @classmethod
    def valid_domain(cls, value):
        return connector("shopify").shop_domain(value)


class ConnectionState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["paused", "disconnected", "pending_auth"]
    revision: int = Field(ge=1)


class StoreLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store_id: UUID
    revision: int = Field(ge=1)


class Handled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: str = Field(min_length=3, max_length=500)


# ---- courier / 3PL files (CON-32) -----------------------------------------------------------
class ImportBody(BaseModel):
    __module__ = "app.ingestion.api.courier"  # OpenAPI schema name, see module docstring
    model_config = ConfigDict(extra="forbid")
    store_id: UUID
    provider_code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,29}$")  # synthetic codes, e.g. 3pl_a
    file_name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=connector("courier").MAX_BYTES)


class ChargePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    action: Literal["match", "dispute", "ignore", "reopen"]
    order_ref: str | None = Field(default=None, min_length=1, max_length=120)
