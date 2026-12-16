"""Request models of the alerts context (SCR-076, SCR-077).

`RulePatch` also exists in costing, so FastAPI names its OpenAPI schema by module
(`app__alerts__api__routes__RulePatch`). `__module__` pins that module so the published
OpenAPI document keeps the name."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Resolve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    comment: str | None = Field(default=None, max_length=500)


class ResolveAll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_type: str | None = None
    comment: str | None = Field(default=None, max_length=500)


class RulePatch(BaseModel):
    __module__ = "app.alerts.api.routes"  # OpenAPI schema name, see module docstring
    model_config = ConfigDict(extra="forbid")
    revision: int | None = None  # None = first change from the default
    enabled: bool | None = None
    priority: Literal["major", "minor"] | None = None
    params: dict[str, int | str] | None = None
    dedup_ttl_hours: int | None = Field(default=None, ge=1, le=720)
    escalate_after_hours: int | None = Field(default=None, ge=1, le=720)
    channels: list[Literal["in_app", "email"]] | None = Field(default=None, min_length=1)
    recipients: list[UUID] | None = Field(default=None, max_length=50)
    excluded_products: list[UUID] | None = Field(default=None, max_length=500)
    excluded_stores: list[UUID] | None = Field(default=None, max_length=100)
