"""Reporting API (WP-11 / WP-25; SCR-110..113). Reads need profit.read; saving exports,
schedules, cash entries and account mapping are writes (CSRF, demo read-only, audit).

Aggregates the reporting resource routers in their published order (app.main also includes
app.reporting.api.parallel_run and app.reporting.api.quality right after this router)."""

from fastapi import APIRouter

from app.reporting.api import exports, finance, schedules

router = APIRouter()
for module in (exports, schedules, finance):
    router.include_router(module.router)
