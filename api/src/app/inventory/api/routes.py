"""Inventory API (WP-15; SCR-060..064, SCR-137). Reads need profit.read, changes
inventory.write (CSRF, demo read-only, audit, revisions). Units are integers; money is
4-dp strings with currency. Read only toward providers: nothing is sent to a supplier,
3PL or marketplace.

Aggregates the inventory resource routers in their published order."""

from fastapi import APIRouter

from app.inventory.api import planner, purchase_orders, settings, stock, suppliers

router = APIRouter()
for module in (planner, settings, suppliers, purchase_orders, stock):
    router.include_router(module.router)
