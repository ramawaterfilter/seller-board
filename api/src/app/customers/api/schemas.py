"""Request models of the customers context."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CycleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    variant_id: UUID
    cycle_days: int = Field(ge=1, le=1095)
    grace_days: int = Field(default=14, ge=0, le=365)


class CyclePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    cycle_days: int | None = Field(default=None, ge=1, le=1095)
    grace_days: int | None = Field(default=None, ge=0, le=365)
