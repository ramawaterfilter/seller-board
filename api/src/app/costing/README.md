# `costing` context

## Purpose
Owns what a unit and an order cost apart from marketplace fees: product catalogue costs (COGS
batches, landed cost, bundles, cost files and feeds), expenses, fulfilment profiles, payment-fee
rules, order inclusion rules, return cost profiles, and the classification of ledger fee codes
into P&L lines. It stores inputs only; profit figures are computed on read by `profit`.

Work packages: WP-07 (fee taxonomy, refund settings), WP-09 (products and COGS), WP-10
(expenses), WP-13 / WP-35 (fulfilment, payment fees, order rules, returns).

## Owned schema and tables
Schema `cost`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `cost.product`, `cost.product_variant`, `cost.sku_map` | catalogue and channel identifiers | `ingestion` (Shopify normalize); `repo/bundles.py` sets `is_bundle` | mutable |
| `cost.cost_batch` | one unit cost from a receipt date (manual, import, feed, purchase order, bundle) | `repo/batches.py`, `repo/bundles.py`, `repo/imports.py` | revisioned, soft-deleted |
| `cost.batch_element` | landed-cost elements of a batch | `repo/batches.py` | revisioned, soft-deleted |
| `cost.bundle_component` | bundle composition | `repo/bundles.py` | replaced per bundle |
| `cost.import_batch` | applied cost files (sha256 idempotency) | `repo/imports.py` | append-only |
| `cost.cogs_feed` | recurring HTTPS cost feeds | `repo/feeds.py` | revisioned |
| `cost.expense` | indirect / variable expenses | `repo/expenses.py` | revisioned, soft-deleted |
| `cost.fulfilment_profile`, `cost.payment_fee_rule` | shipping, pick & pack, payment fees | `repo/fulfilment.py`, `repo/payment_rules.py`, `repo/common.py` | revisioned, soft-deleted |
| `cost.order_inclusion_rule`, `cost.return_cost_profile`, `cost.return_surcharge` | order inclusion and return costs | `repo/order_rules.py`, `repo/return_costs.py`, `repo/common.py` | revisioned, soft-deleted |

Also catalogue rows the ingestion Shopify normaliser creates (`cost.product`,
`cost.product_variant`, `cost.sku_map`; `repo/products.py`, via `service/products.py`). Store
shipping policy / refund settings go through `app.workspace.service.settings` and fee-code
classification through `app.ledger.service.records`. Read: `ws.workspace` timezone, `ledger.order_header` / `order_line` / `fee_event`.

Migrations: `api/alembic/versions/0007_ledger_core.py`, `0010_expenses.py`,
`0011_fulfilment_fee_profiles.py`, `0012_order_rules_returns.py`, `0021_cogs_completion.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `rules.py` | pure Decimal logic, no I/O |
| `repo/` | `products.py`, `batches.py`, `bundles.py`, `imports.py`, `feeds.py`, `fees.py`, `expenses.py`, `fulfilment.py`, `payment_rules.py`, `order_rules.py`, `return_costs.py`, `stores.py`, `common.py` | all SQL for this context |
| `service/` | `products.py`, `costs.py`, `feeds.py`, `fees.py`, `expenses.py`, `fulfilment.py`, `order_rules.py`, `stores.py`, `batches.py`, `records.py`, `feed_fetch.py` | transactions, validation, audit |
| `api/` | `products.py`, `fees.py`, `expenses.py`, `fulfilment.py`, `order_rules.py`, `costs.py`, `routes.py` (aggregator), `schemas.py`, `common.py` | thin routers |

`app.main` includes `api/routes.py` (aggregating the first five routers in order) then
`api/costs.py`. Route handler names are the OpenAPI operationIds: do not rename them.
`api/schemas.py` pins `__module__` on `ImportBody`, `RuleBody`, `RulePatch` so their
module-qualified OpenAPI schema names stay stable.

## Endpoints
All under `/api/v1`. Reads need `costing.read`, writes `costing.write` (`api/common.py`).

| Method | Path | Service call | Error codes |
|---|---|---|---|
| GET | `/products` | `products.list_products` | |
| GET, POST | `/variants/{variant_id}/cost-batches` | `products.variant_batches`, `products.create_batch` | `NOT_FOUND`, `BATCH_EXISTS` |
| PATCH, DELETE | `/cost-batches/{batch_id}` | `products.update_batch`, `products.delete_batch` | `NO_CHANGES`, `REVISION_CONFLICT`, `BUNDLE_BATCH_DERIVED` |
| GET, PATCH | `/fee-taxonomy[/{taxonomy_id}]` | `fees.taxonomy`, `fees.classify` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET, POST, PATCH, DELETE | `/expenses[/{expense_id}]` | `expenses.*` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET, POST, PATCH, DELETE | `/fulfilment-profiles[/{profile_id}]` | `fulfilment.*_profile(s)` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| PATCH | `/stores/{store_id}/shipping-policy` | `stores.set_shipping_policy` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET, POST, PATCH, DELETE | `/payment-fee-rules[/{rule_id}]` | `fulfilment.*_rule(s)` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET, POST, PATCH, DELETE | `/order-inclusion-rules[/{rule_id}]` | `order_rules.*_inclusion_rule(s)` | `RULE_EXISTS`, `REVISION_CONFLICT` |
| GET, POST, PATCH, DELETE | `/return-cost-profiles[/{profile_id}]` | `order_rules.*_return_profile(s)` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET | `/landed-cost` | `costs.landed` | |
| PUT | `/cost-batches/{batch_id}/elements` | `costs.put_elements` | `CURRENCY_MISMATCH`, `UNITS_REQUIRED`, `LANDED_COST_NEGATIVE` |
| GET, PUT | `/bundles[/{variant_id}]` | `costs.bundles`, `costs.put_bundle` | `BUNDLE_SELF_REFERENCE`, `BUNDLE_NESTED` |
| GET, POST | `/cost-import` | `costs.imports`, `costs.import_file` | `IMPORT_COLUMNS`, `IMPORT_TOO_LARGE`, `IMPORT_HAS_ERRORS` |
| GET | `/cost-export` | `costs.export` | |
| GET, POST, PATCH | `/cogs-feeds[/{feed_id}]` | `feeds.list_feeds`, `feeds.add`, `feeds.patch` | `FEED_URL_INVALID`, `FEED_URL_BLOCKED` |
| POST | `/cogs-feeds/{feed_id}/run` | `feeds.run_now` | `FEED_PAUSED`, `FEED_UNREACHABLE` |
| PUT | `/stores/{store_id}/refund-settings` | `stores.set_refund_settings` | `REVISION_CONFLICT` |

## Invariants
- Money is `Decimal` from string input to `NUMERIC(18,4)` storage; on the wire `money()` returns a
  4-dp string with its currency, rates a 6-dp string (`api/common.py`).
- Rows are soft-deleted (`deleted_at`) and revision-checked (409 `REVISION_CONFLICT`); every
  write appends `platform.audit_log` in the same transaction.
- A bundle batch is derived from its components only (CALC-005); a date with a missing component
  cost gets no batch, never a partial sum. Bundle batches cannot be edited directly.
- A cost file is applied once per sha256; `validate_only` writes nothing, not even audit.
- Feed URLs are untrusted: HTTPS only, public addresses only, no redirects, 1 MB cap
  (`service/feed_fetch.py`).
- RTO orders always keep their costs (CALC-104).
- No closed-period guard yet (CALC-024).

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-005 | calculation | `domain/rules.py::bundle_unit_cost`, `service/costs.py::recompute_bundle` | `api/tests/costing/test_cogs_completion.py` |
| CALC-008 | calculation | `domain/rules.py::landed_unit`, `service/costs.py::set_elements` | `test_cogs_completion.py`, GV-012, GV-013 |
| CALC-009, CALC-082 | calculation | `domain/rules.py`, `service/stores.py::set_refund_settings` | GV-016, GV-138, GV-122; REQ-031, REQ-167 in `test_cogs_completion.py` |
| CALC-086 | calculation | `service/batches.py::create_po_batch` | `api/tests/inventory/test_inventory_api.py` |
| CALC-087 | calculation | `domain/rules.py::match_master`, `service/costs.py::_variants` | GV-127 |
| REQ-023, REQ-025..027, REQ-166 | requirement | `api/costs.py` | `test_cogs_completion.py` |
| REQ-021, REQ-030 | requirement | products, batches, fee taxonomy | `test_costing_api.py` |
| REQ-036, REQ-037 | requirement | expenses | `test_expenses_api.py` |
| REQ-033..035 | requirement | fulfilment profiles, payment-fee rules | `test_fulfilment_api.py` |
| REQ-090, REQ-091 | requirement | order inclusion rules, return profiles | `test_order_rules_api.py` |

Golden vectors run in `api/tests/golden/test_vectors.py`.

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| in | `inventory` | `app.costing.service.batches.create_po_batch` | closed purchase order -> COGS batch (F-C11) |
| in | `profit` | `app.costing.domain.rules.return_cost` | return cost of a refund (CALC-009) |
| out | `platform` | `app.platform.audit.append_audit`, `app.platform.http.deps` | audit, HTTP guards |

## Background jobs
None. Feeds run only on request ("Run now"); scheduled runs wait for the background worker.

## Tests
- Unit and API: `api/tests/costing/`
- Golden vectors: `api/tests/golden/` (CALC-005, CALC-008, CALC-009, CALC-082, CALC-087)
- Layer rules: `api/tests/architecture/test_layers.py`
