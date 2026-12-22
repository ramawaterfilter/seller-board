from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from redis.asyncio import Redis

from app.advertising.api.routes import router as ad_spend_router
from app.alerts.api.routes import router as alerts_router
from app.b2b.api.routes import router as b2b_router
from app.costing.api.costs import router as costs_router
from app.costing.api.routes import router as costing_router
from app.customers.api.routes import router as customers_router
from app.errors import ErrorEnvelope, install_error_handlers
from app.ingestion.api.courier import router as courier_router
from app.ingestion.api.shopify import router as shopify_router
from app.ingestion.api.uploads import router as uploads_router
from app.ingestion.api.webhooks import router as webhook_router
from app.inventory.api.routes import router as inventory_router
from app.moneyback.api.routes import router as moneyback_router
from app.platform.database import Database
from app.platform.diagnostics import router as diagnostics_router
from app.platform.health import router
from app.platform.help import router as help_router
from app.platform.http.if_match import IfMatchMiddleware
from app.profit.api.explain import router as explain_router
from app.profit.api.mix import router as mix_router
from app.profit.api.refunds import router as refunds_router
from app.profit.api.routes import router as profit_router
from app.profit.api.targets import router as targets_router
from app.reporting.api.parallel_run import router as parallel_run_router
from app.reporting.api.quality import router as quality_router
from app.reporting.api.routes import router as reporting_router
from app.settings import Settings, get_settings
from app.tax.api.routes import router as tax_router
from app.workspace.api.auth import router as auth_router
from app.workspace.api.periods import router as periods_router
from app.workspace.api.settings import router as settings_router
from app.workspace.api.users import router as users_router
from app.workspace.service.email_otp import NullEmailSender


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.database = (
            Database(settings.database_url.get_secret_value()) if settings.database_url else None
        )
        app.state.redis = (
            Redis.from_url(
                settings.redis_url.get_secret_value(), socket_connect_timeout=2, socket_timeout=2
            )
            if settings.redis_url
            else None
        )
        try:
            yield
        finally:
            if app.state.redis:
                await app.state.redis.aclose()
            if app.state.database:
                await app.state.database.close()

    app = FastAPI(
        title="Rama Commerce Intelligence",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url=None,
        lifespan=lifespan,
        responses={
            status: {"model": ErrorEnvelope}
            for status in (400, 401, 403, 404, 409, 412, 422, 429, 500, 503)
        },
    )
    app.state.settings = settings
    app.state.auth_secrets = None
    app.state.email_sender = NullEmailSender()
    app.add_middleware(IfMatchMiddleware)  # inside trace_request, so errors carry its trace id

    @app.middleware("http")
    async def trace_request(request: Request, call_next):
        request.state.trace_id = uuid4().hex
        response = await call_next(request)
        response.headers["X-Trace-ID"] = request.state.trace_id
        if request.url.path.startswith(("/api/v1/auth/", "/api/v1/me")):
            response.headers["Cache-Control"] = "no-store"
        return response

    install_error_handlers(app)
    app.include_router(router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(shopify_router, prefix="/api/v1")
    app.include_router(webhook_router, prefix="/api/v1")
    app.include_router(users_router, prefix="/api/v1")
    app.include_router(settings_router, prefix="/api/v1")
    app.include_router(periods_router, prefix="/api/v1")
    app.include_router(profit_router, prefix="/api/v1")
    app.include_router(costing_router, prefix="/api/v1")
    app.include_router(costs_router, prefix="/api/v1")
    app.include_router(ad_spend_router, prefix="/api/v1")
    app.include_router(refunds_router, prefix="/api/v1")
    app.include_router(courier_router, prefix="/api/v1")
    app.include_router(uploads_router, prefix="/api/v1")
    app.include_router(customers_router, prefix="/api/v1")
    app.include_router(inventory_router, prefix="/api/v1")
    app.include_router(moneyback_router, prefix="/api/v1")
    app.include_router(alerts_router, prefix="/api/v1")
    app.include_router(reporting_router, prefix="/api/v1")
    app.include_router(parallel_run_router, prefix="/api/v1")
    app.include_router(quality_router, prefix="/api/v1")
    app.include_router(explain_router, prefix="/api/v1")
    app.include_router(mix_router, prefix="/api/v1")
    app.include_router(targets_router, prefix="/api/v1")
    app.include_router(tax_router, prefix="/api/v1")
    app.include_router(b2b_router, prefix="/api/v1")
    app.include_router(diagnostics_router, prefix="/api/v1")
    app.include_router(help_router, prefix="/api/v1")
    return app


app = create_app()
