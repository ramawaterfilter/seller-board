import logging
import re
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException

log = logging.getLogger("rci.api")

# Every code an error envelope can carry (.claude/rules/errors.md): stable, never renamed; the
# OpenAPI ErrorDetail.code enum is built from this set. api/tests/platform/test_error_codes.py
# scans the source and fails on a raised code that is missing here.
ERROR_CODES = frozenset(
    {
        "AD_ACCOUNT_EXISTS",
        "AD_ACCOUNT_PAUSED",
        "ALLOCATION_EXCEEDS_OUTSTANDING",
        "ALLOCATION_EXCEEDS_RECEIPT",
        "ALLOCATION_INVOICE_NOT_POSTED",
        "ALREADY_APPROVED",
        "ALREADY_A_MEMBER",
        "ALREADY_REVERSED",
        "API_VERSION_CHANGED",
        "API_VERSION_UNVERIFIED",
        "AUTH_COOLDOWN",
        "AUTH_LIMITER_UNAVAILABLE",
        "AUTH_REQUIRED",
        "AUTH_SECRETS_UNAVAILABLE",
        "B2B_DOC_IMMUTABLE",
        "B2B_DUPLICATE_OF_CHANNEL_ORDER",
        "B2B_DUPLICATE_REF",
        "B2B_STORE_MISSING",
        "BATCH_EXISTS",
        "BRAND_EXISTS",
        "BUNDLE_BATCH_DERIVED",
        "BUNDLE_NESTED",
        "BUNDLE_SELF_REFERENCE",
        "CANCEL_REQUIRES_FULL_CREDIT_NOTE",
        "CANDIDATE_LOCKED",
        "CLAIM_TRANSITION",
        "CN_EXCEEDS_INVOICE",
        "COMPLIANCE_REF_SET_ONCE",
        "CONNECTOR_NOT_LINKED",
        "CONNECTOR_PAUSED",
        "CONNECTOR_REVOKED",
        "CONNECTOR_SECRETS_UNAVAILABLE",
        "COUNTERPARTY_REQUIRED",
        "CSRF_REJECTED",
        "CURRENCY_MISMATCH",
        "CUSTOMER_EXISTS",
        "CUSTOMER_INACTIVE",
        "CYCLE_EXISTS",
        "DATABASE_UNAVAILABLE",
        "DEDUP_WARNING_UNACKNOWLEDGED",
        "DEMO_READ_ONLY",
        "DEPENDENCIES_NOT_CONFIGURED",
        "DEPENDENCIES_UNAVAILABLE",
        "DISCOUNT_EXCEEDS_VALUE",
        "DISCOUNT_REASON_REQUIRED",
        "DOC_NO_DUPLICATE",
        "DOC_NO_INVALID",
        "DOC_NO_NOT_ALLOWED",
        "DOC_NO_REQUIRED",
        "DOC_SERIES_EXISTS",
        "DOC_SERIES_MISSING",
        "ENTITY_EXISTS",
        "EXIT_CRITERIA_NOT_MET",
        "FEED_NOT_CSV",
        "FEED_PAUSED",
        "FEED_REDIRECT_REFUSED",
        "FEED_UNREACHABLE",
        "FEED_URL_BLOCKED",
        "FEED_URL_INVALID",
        "FILE_ALREADY_IMPORTED",
        "FX_RATE_REQUIRED",
        "GRANTS_REQUIRED",
        "GSTIN_INVALID",
        "GSTIN_REQUIRED",
        "HELP_CATALOGUE_UNAVAILABLE",
        "HSN_RATE_MISSING",
        "HSN_RATE_OVERLAP",
        "HTTP_ERROR",
        "IMPORT_COLUMNS",
        "IMPORT_DEFAULTS_REQUIRED",
        "IMPORT_CONFLICT",
        "IMPORT_CURRENCY",
        "IMPORT_DEPENDENTS",
        "IMPORT_FORMAT",
        "IMPORT_HAS_ERRORS",
        "IMPORT_NOTHING_NEW",
        "IMPORT_TOO_LARGE",
        "INTERNAL_ERROR",
        "INVALID_CREDENTIALS",
        "INVALID_MFA_CODE",
        "INVALID_NAME",
        "INVALID_SCOPE",
        "INVALID_STATE_TRANSITION",
        "INVALID_STATUS",
        "INVITATION_PENDING",
        "INVITATION_UNAVAILABLE",
        "LANDED_COST_NEGATIVE",
        "LAST_ADMIN_REQUIRED",
        "LATER_PERIOD_CLOSED",
        "LINES_REQUIRED",
        "LIST_PRICE_REQUIRED",
        "LUT_EXISTS",
        "LUT_MISSING",
        "MAKER_CHECKER_VIOLATION",
        "MERGE_INVALID",
        "METHOD_NOT_ALLOWED",
        "MFA_NOT_ENROLLED",
        "NOT_CLAIMABLE",
        "NOT_FOUND",
        "NO_CHANGES",
        "ORIGIN_REJECTED",
        "OTP_DELIVERY_UNAVAILABLE",
        "PARALLEL_RUN_B2B",
        "PARALLEL_RUN_CLOSED",
        "PERIOD_CLOSED",
        "PERIOD_NOT_ENDED",
        "PLACE_OF_SUPPLY_REQUIRED",
        "PO_LOCKED",
        "PO_NOTHING_RECEIVED",
        "PO_NUMBER_EXISTS",
        "PO_TRANSITION",
        "PRICE_LIST_EXISTS",
        "PRICE_LIST_INVALID",
        "PRICE_LIST_ITEM_DUPLICATE",
        "REGIME_MISMATCH",
        "REVISION_CONFLICT",
        "RULE_EXISTS",
        "SALESPERSON_EXISTS",
        "SECOND_PERSON_REQUIRED",
        "SELF_DEACTIVATION_FORBIDDEN",
        "SELF_REMOVAL_FORBIDDEN",
        "SHOPIFY_ALREADY_ADDED",
        "SHOPIFY_AUTH_INVALID",
        "SHOPIFY_COUNTRY_MISMATCH",
        "SHOPIFY_CREDENTIALS_REJECTED",
        "SHOPIFY_CURSOR_INVALID",
        "SHOPIFY_MONEY_INVALID",
        "SHOPIFY_NOT_CONNECTED",
        "SHOPIFY_QUERY_FAILED",
        "SHOPIFY_RESPONSE_INVALID",
        "SHOPIFY_RESPONSE_TOO_LARGE",
        "SHOPIFY_SCOPE_MISSING",
        "SHOPIFY_STORE_MISMATCH",
        "SHOPIFY_SYNC_ACTIVE",
        "SHOPIFY_SYNC_LIMIT",
        "SHOPIFY_THROTTLED",
        "SHOPIFY_UNAVAILABLE",
        "SHOPIFY_WRITE_SCOPE_REJECTED",
        "SKU_ALREADY_MAPPED",
        "STORE_ALREADY_LINKED",
        "STORE_CHANNEL_MISMATCH",
        "STORE_ENTITY_MISSING",
        "STORE_EXISTS",
        "STORE_MARKET_MISMATCH",
        "SUPPLIER_STATE_MISSING",
        "TARGET_VERSION_LOCKED",
        "TAX_CODE_REQUIRED",
        "TAX_RATE_CHANGED",
        "TDS_CERTIFICATE_SET_ONCE",
        "TDS_NOT_WITHHELD",
        "TERRITORY_EXISTS",
        "TOTAL_MISMATCH",
        "UNITS_REQUIRED",
        "UNKNOWN_FUNCTION_CODE",
        "VALIDATION_ERROR",
        "VAT_RATE_MISSING",
        "VAT_RATE_OVERLAP",
        "WAREHOUSE_CODE_TAKEN",
        "WAREHOUSE_UNKNOWN",
        "WEAK_PASSWORD",
        "WEBHOOK_INVALID",
        "WEBHOOK_TOO_LARGE",
        "WEBHOOK_UNVERIFIED",
    }
)


# Raised by ws.closed_month_guard (migrations 0029 / 0031, REQ-174): the cost-batch, profile,
# payment-fee rule, inclusion rule, fee taxonomy, FX rate and store-setting triggers all meet it.
PERIOD_GUARD = re.compile(r"PERIOD_CLOSED (\d{4}-\d{2}) (\d{4}-\d{2})(?: (\S+) ?([^\n]*))?")


def closed_period_error(
    closed: str, suggested: str | None, store_id=None, store_name=None, what="The change"
) -> "AppError":
    """422 PERIOD_CLOSED naming the closed month, its store and the first month allowed."""
    store = str(store_id) if store_id and store_id != "-" else None
    where = f" of {store_name}" if store and store_name else ""
    return AppError(
        422,
        "PERIOD_CLOSED",
        f"{what} would alter closed period {closed}{where}; use {suggested} or later.",
        {
            "closed_period": closed,
            "suggested_period": suggested,
            "store_id": store,
            "store_name": (store_name or None) if store else None,
        },
    )


def period_closed(exc: Exception) -> "AppError | None":
    """The 422 PERIOD_CLOSED for a closed-month guard violation, else None."""
    found = PERIOD_GUARD.search(str(getattr(exc, "orig", exc)))
    if not found:
        return None
    closed, suggested, store_id, store_name = found.groups()
    return closed_period_error(closed, suggested, store_id, store_name)


class ErrorDetail(BaseModel):
    code: str = Field(json_schema_extra={"enum": sorted(ERROR_CODES)})
    message: str
    details: dict = Field(default_factory=dict)
    trace_id: str


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status, self.code, self.message, self.details = status, code, message, details
        super().__init__(message)


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    details: dict | None = None,
    headers: dict | None = None,
) -> JSONResponse:
    trace_id = getattr(request.state, "trace_id", uuid4().hex)
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
                "trace_id": trace_id,
            }
        },
        headers={**(headers or {}), "X-Trace-ID": trace_id},
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def application_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(request, exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
        return error_response(
            request,
            exc.status_code,
            codes.get(exc.status_code, "HTTP_ERROR"),
            str(exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Do not echo rejected values: future auth requests can contain secrets.
        issues = [{"location": list(e["loc"]), "type": e["type"]} for e in exc.errors()]
        return error_response(
            request, 400, "VALIDATION_ERROR", "Request validation failed.", {"issues": issues}
        )

    @app.exception_handler(DBAPIError)
    async def database_error(request: Request, exc: DBAPIError) -> JSONResponse:
        guard = period_closed(exc)
        if guard is None:
            return error_response(request, 500, "INTERNAL_ERROR", "An unexpected error occurred.")
        return error_response(request, guard.status, guard.code, guard.message, guard.details)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # The client gets the generic message only; the operator gets the traceback with the same
        # trace id in the server log (the engine hides SQL parameters: hide_parameters=True).
        response = error_response(request, 500, "INTERNAL_ERROR", "An unexpected error occurred.")
        log.error(
            "unhandled error trace_id=%s %s %s",
            response.headers.get("X-Trace-ID"),
            request.method,
            request.url.path,
            exc_info=exc,
        )
        return response
