"""Request models of the Money Back API (WP-16). Amounts arrive as strings (never floats) and
become Decimal in the service layer."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AMOUNT = r"^\d{1,14}(\.\d{1,4})?$"


class CandidatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    status: Literal["open", "ignored"]


class ClaimBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int  # the candidate's
    claimed_amount: str = Field(pattern=AMOUNT)
    case_reference: str | None = Field(default=None, max_length=120)
    policy_version: str | None = Field(default=None, max_length=120)
    evidence_note: str | None = Field(default=None, max_length=1000)
    deadline: date | None = None


class ClaimPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    status: Literal["appealed", "rejected", "withdrawn"] | None = None
    case_reference: str | None = Field(default=None, max_length=120)
    appeal_note: str | None = Field(default=None, max_length=1000)
    evidence_note: str | None = Field(default=None, max_length=1000)


class CreditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    amount: str = Field(pattern=AMOUNT)
    units: int | None = Field(default=None, ge=1, le=10**7)
    received_on: date
    reference: str | None = Field(default=None, max_length=120)
