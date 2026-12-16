"""Connector registry (plan §5.1): one folder per provider under `ingestion/connectors/`, one
line here. A provider module is imported on first use. Routers reach connector facts (domain
validation, size limits) only through this map; services may import their connector directly.
Every registered connector is read-only (no write scope is ever requested)."""

from importlib import import_module
from types import ModuleType

CONNECTORS = {
    "shopify": "app.ingestion.connectors.shopify.client",  # CON-05, GraphQL Admin, read scopes
    "courier": "app.ingestion.connectors.courier.parse",  # CON-32, uploaded files only
}


def connector(provider: str) -> ModuleType:
    return import_module(CONNECTORS[provider])
