# `inventory` context

## Purpose
Owns physical stock and purchasing: warehouses and their fulfilment links, daily stock snapshots,
stock movements, per-product planning settings, suppliers and purchase orders. It computes the
planner (velocity, cover, reorder, stock value and risk) and stock reconciliation on read.
It is read-only toward providers: nothing is sent to a supplier, 3PL or marketplace.

Work packages: WP-15 (planner, purchase orders, reconciliation); WP-31 F-M09 (B2B stock
movements through `service/movements.py`).

## Owned schema and tables
Schema `inv`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `inv.warehouse`, `inv.fulfilment_source`, `inv.location_map` | warehouses (+ `stock_source`), store -> warehouse, location pools (CALC-092; NULL warehouse = not stock; feed locations use source `3pl_file`) | `repo/stock.py`, `repo/demo.py` | revisioned |
| `inv.stock_feed`, `inv.stock_feed_run` | published CSV stock feeds and their run history | `repo/stock.py` | feed revisioned; runs append-only |
| `inv.stock_snapshot` | units per warehouse, product and day | `repo/stock.py` (feeds; Shopify levels from `ingestion` via `service/stock_feeds.py`), `repo/demo.py` | append per day |
| `inv.stock_movement` | received / removed / adjust units | `repo/purchase_orders.py`, `repo/movements.py`, `repo/demo.py` | append-only |
| `inv.product_setting` | planning settings per product (SCR-137) | `repo/settings.py` | revisioned |
| `inv.supplier` | suppliers (SCR-062) | `repo/suppliers.py` | revisioned, soft-deleted |
| `inv.purchase_order`, `inv.purchase_order_line` | purchase orders (SCR-061, SCR-063) | `repo/purchase_orders.py` | revisioned; closed / cancelled orders are locked |

Migrations: `api/alembic/versions/0015_inventory.py`, `0025_stock_feeds.py` (feeds, revisions, `inv.claim_due_stock_feed()` for the worker).

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `planner.py` | pure Decimal planning math |
| `repo/` | `read.py` (planner read model), `settings.py`, `suppliers.py`, `purchase_orders.py`, `movements.py`, `demo.py` | all SQL for this context |
| `service/` | `planner.py`, `settings.py`, `suppliers.py`, `purchase_orders.py`, `movements.py`, `demo.py` | transactions, validation, audit |
| `api/` | `planner.py`, `settings.py`, `suppliers.py`, `purchase_orders.py`, `routes.py` (aggregator), `schemas.py`, `common.py` | thin routers |

`app.main` includes `api/routes.py`, which aggregates the resource routers in their published
order. Route handler names are the OpenAPI operationIds: do not rename them. `api/schemas.py`
pins `SettingsBody.__module__` so its module-qualified OpenAPI schema name stays stable.

## Endpoints
All under `/api/v1/inventory`. Reads need `profit.read`, writes `inventory.write` (`api/common.py`).

| Method | Path | Service call | Error codes |
|---|---|---|---|
| GET | `/planner` | `planner.planner_page` | |
| GET | `/history` | `planner.history_page` | |
| GET | `/warehouses` | `planner.warehouse_list` | |
| GET, PUT | `/products/{variant_id}/settings` | `settings.get`, `settings.save` | `NOT_FOUND`, `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET, POST | `/suppliers` | `suppliers.list_suppliers`, `suppliers.create` | |
| PATCH | `/suppliers/{supplier_id}` | `suppliers.update` | `NO_CHANGES`, `NOT_FOUND`, `REVISION_CONFLICT` |
| GET, POST | `/purchase-orders` | `purchase_orders.list_orders`, `purchase_orders.create` | `VALIDATION_ERROR`, `NOT_FOUND`, `PO_NUMBER_EXISTS` |
| GET | `/shipments` | `purchase_orders.inbound` | |
| PATCH | `/purchase-orders/{order_id}` | `purchase_orders.update` | `NO_CHANGES`, `REVISION_CONFLICT`, `PO_LOCKED`, `PO_TRANSITION` |
| POST | `/purchase-orders/{order_id}/receive` | `purchase_orders.receive` | `PO_TRANSITION`, `NOT_FOUND` |
| POST | `/purchase-orders/{order_id}/close` | `purchase_orders.close` | `PO_TRANSITION`, `PO_NOTHING_RECEIVED` |
| GET, PUT | `/locations` | `stock_feeds.warehouses` + `locations`, `stock_feeds.map_location` | `WAREHOUSE_UNKNOWN`, `REVISION_CONFLICT` |
| POST | `/warehouses` | `stock_feeds.create_warehouse` | `WAREHOUSE_CODE_TAKEN` |
| PATCH | `/warehouses/{warehouse_id}` | `stock_feeds.update_warehouse` | `NO_CHANGES`, `NOT_FOUND`, `REVISION_CONFLICT` |
| GET, POST | `/stock-feeds` | `stock_feeds.feeds`, `stock_feeds.create_feed` | `FEED_URL_INVALID`, `FEED_URL_BLOCKED`, `FEED_UNREACHABLE` |
| PATCH | `/stock-feeds/{feed_id}` | `stock_feeds.update_feed` | `NO_CHANGES`, `NOT_FOUND`, `REVISION_CONFLICT` |
| POST | `/stock-feeds/{feed_id}/validate`, `/run` | `stock_feeds.run_feed` (result status `ok`, `INVALID_ROWS` or a fetch code) | `NOT_FOUND`, `FEED_PAUSED` |

## Invariants
- Units are integers; money is `Decimal` and leaves as a 4-dp string with its currency
  (`api/common.py`). Unknown cost, price or velocity stays null, never 0 (stock value counts
  `unknown_value`).
- Each PO line counts once in the pipeline (CALC-039); shared locations count once per pool
  (CALC-092).
- Closing a purchase order allocates freight over received units (CALC-086) and creates one
  COGS batch per received line through `costing.service.batches.create_po_batch`.
- Every write is revision-checked (409 `REVISION_CONFLICT`) and appends `platform.audit_log` in
  the same transaction.
- Purchase-order and receipt dates are the workspace's local business day.
- Each warehouse counts stock from one source: Shopify or a stock feed (`repo/stock.py::FEED_OWNED`;
  automatic = feed when an active feed's location maps to it). Shopify normalize skips feed-owned
  warehouses and "not stock" locations. A feed run writes all rows or none.
- Due feeds run from the sync worker tick (`service/stock_feeds.py::run_due`) as the feed's creator.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-037, CALC-038, CALC-039, CALC-062 | calculation | `domain/planner.py`, `service/planner.py::planner` | `api/tests/inventory/test_inventory_api.py`; GV-063, GV-133, GV-039, GV-038, GV-134, GV-085, GV-142 |
| CALC-063, CALC-064, CALC-065, CALC-089 | calculation | `domain/planner.py` | GV-086, GV-087, GV-088, GV-129 |
| CALC-040 | calculation | `domain/planner.py::reconcile`, `service/planner.py::reconciliation` | `test_inventory_api.py`; GV-052 |
| CALC-086 | calculation | `domain/planner.py::landed_costs`, `service/purchase_orders.py::close` | `test_inventory_api.py`; GV-126 |
| CALC-092 | calculation | `domain/planner.py::pool_units` | GV-132 |
| REQ-056, REQ-102 | requirement | planner | `test_planner_rows_follow_snapshots_pipeline_and_settings` |
| REQ-062 | requirement | reconciliation | `test_reconciliation_balances_except_the_seeded_shrinkage` |
| REQ-059, REQ-086 | requirement | purchase orders | `test_purchase_order_lifecycle_creates_landed_cost_batches` |
| REQ-060 | requirement | inbound shipments | `test_inbound_shipments_show_received_share` |

Golden vectors run in `api/tests/golden/test_vectors.py`.

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `profit` | `app.profit.service.report` | report scope, period, FX, trailing unit economics |
| out | `costing` | `app.costing.service.batches.create_po_batch` | closed purchase order -> COGS batch (F-C11) |
| in | `b2b` | `app.inventory.service.movements.record` | B2B dispatch and sellable returns (F-M09) |
| in | `alerts`, `moneyback`, `reporting` | `app.inventory.service.planner` | planner rows, visible warehouses, reconciliation |

## Background jobs
None. Planner and reconciliation are computed on read per request.

## Tests
- Unit and API: `api/tests/inventory/`
- Golden vectors: `api/tests/golden/` (CALC ids above)
- Layer rules: `api/tests/architecture/test_layers.py`
