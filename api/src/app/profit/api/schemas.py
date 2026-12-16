"""Request models of the profit context (targets, WP-36 / REQ-082). Money arrives as strings
(never floats) and becomes Decimal in the service layer.

`ImportBody` also exists in other contexts, so FastAPI names its OpenAPI schema by module
(`app__profit__api__targets__ImportBody`). `__module__` pins the pre-split module so the
published OpenAPI document keeps that name."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Version = Literal["budget", "forecast", "stretch"]
Metric = Literal["sales", "net_profit", "ad_spend", "net_sales", "orders", "units"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetBody(Strict):
    scope_type: Literal["consolidated", "entity", "channel"]
    legal_entity_id: str | None = None
    channel_code: str | None = None
    metric_code: Metric
    period_key: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    version: Version = "budget"
    target_value: str = Field(max_length=24)
    revision: int | None = None


class ImportBody(Strict):
    __module__ = "app.profit.api.targets"  # OpenAPI schema name, see module docstring
    content: str = Field(min_length=1, max_length=1_000_000)
    version: Version = "budget"
    validate_only: bool = True


class CopyBody(Strict):
    year: int = Field(ge=2000, le=2100)
    version: Version = "budget"
    uplift_pct: str = Field(default="0", pattern=r"^-?\d{1,3}(\.\d{1,6})?$")
    entity: str = ""
    channel: str = ""


class LockBody(Strict):
    year: int = Field(ge=2000, le=2100)
    version: Version = "budget"
