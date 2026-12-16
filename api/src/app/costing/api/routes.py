"""Costing API (WP-09 products & COGS batches, WP-07 fee taxonomy; replica M5a).

Aggregates the costing resource routers in their published order (app.main also includes
app.costing.api.costs right after this router). Writes carry the row revision (409
REVISION_CONFLICT when stale) and append platform.audit_log in the same transaction.
"""

from app.costing.api import expenses, fees, fulfilment, order_rules, products
from fastapi import APIRouter

router = APIRouter()
for module in (products, fees, expenses, fulfilment, order_rules):
    router.include_router(module.router)
