"""Request models of the reporting context (exports, schedules, finance, parallel run). Money
arrives as strings (never floats) and becomes Decimal in the service layer.

`RunBody` and `ImportBody` also exist in other contexts, so FastAPI names their OpenAPI schemas
by module (`app__reporting__api__routes__RunBody`, ...). `__module__` pins the pre-split module
so the published OpenAPI document keeps those names; the parallel-run `RunBody` lives here as
`ParallelRunBody` with `__qualname__` and title pinned to `RunBody` for the same reason."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.platform.http.report_query import Filters

Format = Literal["csv", "xlsx", "json", "bundle"]


# ---- report exports and schedules (SCR-110, SCR-111) ---------------------------------------
class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = "mtd"
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    entity: str = "consolidated"
    channel: str = ""
    store: str = ""
    currency: str = ""

    def filters(self) -> Filters:
        return Filters(
            self.entity, self.channel, self.store, self.period, self.from_, self.to, self.currency
        )


class RunBody(BaseModel):
    __module__ = "app.reporting.api.routes"  # OpenAPI schema name, see module docstring
    model_config = ConfigDict(extra="forbid")
    format: Format = "csv"
    params: Params = Field(default_factory=Params)


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    report_code: str
    params: Params = Field(default_factory=Params)
    frequency: Literal["daily", "weekly", "monthly"] = "weekly"
    hour: int = Field(default=6, ge=0, le=23)
    format: Format = "xlsx"
    destination: Literal["email", "signed_link"] = "signed_link"
    destination_ref: str | None = Field(default=None, max_length=320)


class SchedulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    enabled: bool | None = None
    frequency: Literal["daily", "weekly", "monthly"] | None = None
    hour: int | None = Field(default=None, ge=0, le=23)
    format: Format | None = None


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


# ---- finance (SCR-112, SCR-113) ------------------------------------------------------------
class CashEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    kind: Literal["opening", "investment", "loan", "dividend", "other_in", "other_out"]
    amount: str = Field(pattern=r"^\d{1,14}(\.\d{1,4})?$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    note: str | None = Field(default=None, max_length=200)


class Accounts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accounts: dict[str, str]


# ---- parallel run (SCR-114; WP-34) ---------------------------------------------------------
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParallelRunBody(Strict):
    __module__ = "app.reporting.api.parallel_run"  # OpenAPI schema name, see module docstring
    __qualname__ = "RunBody"
    model_config = ConfigDict(title="RunBody")
    store_id: UUID
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    ends_on: date
    settings_profile: Literal["mirror", "as_configured"] = "mirror"


class ImportBody(Strict):
    __module__ = "app.reporting.api.parallel_run"  # OpenAPI schema name, see module docstring
    file_name: str = Field(min_length=1, max_length=200)
    export_kind: Literal["dashboard_by_day", "dashboard_by_month"]
    content: str = Field(min_length=1, max_length=1_000_000)
    validate_only: bool = True


class ExplainBody(Strict):
    explained_by: Literal[
        "known_config_gap", "timing_lag", "fx_presentation", "data_fix", "vendor_defect", "other"
    ]
    explanation: str = Field(min_length=1, max_length=500)


class SignOff(Strict):
    revision: int


class ToleranceBody(Strict):
    metric_code: str = Field(max_length=40)
    grain: Literal["day", "month"]
    abs_tolerance: str = Field(pattern=r"^\d{1,14}(\.\d{1,4})?$")
    pct_tolerance: str = Field(pattern=r"^0(\.\d{1,6})?$")
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
