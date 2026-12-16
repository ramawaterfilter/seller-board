"""Request models of the workspace context (authentication, users and roles, settings).

`SettingsBody` also exists in another context, so FastAPI names its OpenAPI schema by module
(`app__workspace__api__settings__SettingsBody`). `__module__` pins the pre-split module so the
published OpenAPI document keeps that name."""

from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.workspace.service.users import EMAIL_PATTERN
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

Channel = Literal["amazon", "shopify", "b2b", "walmart", "ebay", "tiktok_shop", "other"]
ROLE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}$"


# ---- authentication ------------------------------------------------------------------------
class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: SecretStr = Field(min_length=1, max_length=1024)
    method: Literal["totp", "email"] = "totp"


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge_id: UUID
    code: SecretStr

    @field_validator("code")
    @classmethod
    def six_digits(cls, value: SecretStr):
        code = value.get_secret_value()
        if len(code) != 6 or any(c not in "0123456789" for c in code):
            raise ValueError("Enter a six-digit verification code.")
        return value


# ---- users and roles -----------------------------------------------------------------------
class GrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    function_code: str = Field(min_length=1, max_length=64)
    product_scope: str = Field(default="*", max_length=64)
    market_scope: str = Field(default="*", max_length=64)


class GrantsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_name: str = Field(default="member", min_length=1, max_length=64, pattern=ROLE_PATTERN)
    grants: list[GrantBody] = Field(min_length=1, max_length=50)


class InviteBody(GrantsBody):
    email: str = Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN)


class StatusBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "disabled"]


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=16, max_length=256)
    password: SecretStr = Field(min_length=1, max_length=1024)
    display_name: str = Field(min_length=1, max_length=120)


# ---- workspace settings, stores, legal entities, brands ------------------------------------
def _clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("must not contain control characters")
    return value


def _clean_code(value: str) -> str:
    value = value.strip().upper()
    if not value:
        raise ValueError("must not be blank")
    return value


def _known_timezone(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unknown IANA timezone") from exc
    return value


class SettingsBody(BaseModel):
    __module__ = "app.workspace.api.settings"  # OpenAPI schema name, see module docstring
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    reporting_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    fx_policy: Literal["order", "posted", "settlement"] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    period_start_day: int | None = Field(default=None, ge=1, le=31)
    fiscal_year_start_month: int | None = Field(default=None, ge=1, le=12)
    # REQ-008: data retention 18-120 months; the PII window (<= 30 days) is fixed, not a setting.
    retention_months: int | None = Field(default=None, ge=18, le=120)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str | None) -> str | None:
        return _known_timezone(value)


class StoreBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    channel: Channel
    market: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    timezone: str = Field(min_length=1, max_length=64)
    period_start_day: int = Field(default=1, ge=1, le=31)
    legal_entity_id: UUID | None = None
    brand_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("market")
    @classmethod
    def _market(cls, value: str) -> str:
        return _clean_code(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str) -> str:
        cleaned = _known_timezone(value)
        assert cleaned is not None  # Field is required; guard keeps mypy honest.
        return cleaned


class StorePatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    channel: Channel | None = None
    market: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    period_start_day: int | None = Field(default=None, ge=1, le=31)
    active: bool | None = None
    legal_entity_id: UUID | None = None
    brand_id: UUID | None = None
    tax_basis: Literal["inclusive", "exclusive"] | None = None  # REQ-040

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)

    @field_validator("market")
    @classmethod
    def _market(cls, value: str | None) -> str | None:
        return None if value is None else _clean_code(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str | None) -> str | None:
        return _known_timezone(value)


class LegalEntityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    country: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("country")
    @classmethod
    def _country(cls, value: str) -> str:
        return _clean_code(value)


class LegalEntityPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    country: str | None = Field(default=None, min_length=1, max_length=64)
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)

    @field_validator("country")
    @classmethod
    def _country(cls, value: str | None) -> str | None:
        return None if value is None else _clean_code(value)


class BrandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _clean_name(value)


class BrandPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)
