# `customers` context

## Purpose
Customer economics: LTV window set, acquisition cohorts, repeat buyers and the replenishment due
list, all built from the profit engine at order grain so every figure reconciles with the P&L.
Buyers appear only as pseudonyms (market + hashed id prefix). No attribution, campaigns or
contact data (omitted v0.3); repeat orders are never labelled subscriptions (F-F04 CONDITIONAL).

Work packages: WP-14.

## Owned schema and tables
Schema `cust`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `cust.replenishment_cycle` | repurchase cycle and grace per product | `repo/cycles.py` | revisioned, soft-deleted |

Read: `ledger.order_header` (hashed `customer_id`), `ws.store`, `ws.brand`, `cost.product_variant`.

Migrations: `api/alembic/versions/0014_customer_replenishment.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `ltv.py` | pure Decimal logic, no I/O |
| `repo/` | `read.py` (buyer per order), `cycles.py` | all SQL for this context |
| `service/` | `facts.py` (order facts), `reports.py` (report bodies), `cycles.py` | transactions, audit |
| `api/` | `routes.py`, `schemas.py` | thin router |

## Endpoints
All under `/api/v1/customers`. Reads need `profit.read`, cycle settings `costing.write`.

| Method | Path | Service call | Error codes |
|---|---|---|---|
| GET | `/ltv` | `reports.ltv_overview` | |
| GET | `/cohorts` | `reports.cohort_table` | |
| GET | `/repeat` | `reports.repeat_report` | |
| GET | `/replenishment` | `reports.replenishment` | |
| POST | `/replenishment-cycles` | `cycles.create` | `NOT_FOUND`, `CYCLE_EXISTS` |
| PATCH, DELETE | `/replenishment-cycles/{cycle_id}` | `cycles.update`, `cycles.delete` | `NO_CHANGES`, `NOT_FOUND`, `REVISION_CONFLICT` |

## Invariants
- Sales are net sales ex tax (CALC-002), contribution is before ads (CALC-013); an order with
  `FX_MISSING` contributes null, never 0, and the response carries the flag.
- Ratios are ratios of sums; a zero denominator is null (`domain/ltv.py::ratio`).
- Windows reaching before the available history are flagged incomplete; immature cohort months
  are `IMMATURE`, never a partial number.
- Cycle writes are revision-checked and append `platform.audit_log` in the same transaction.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-084 | calculation | `domain/ltv.py::window_set` | `test_ltv_window_set_matches_the_ledger`; GV-124 |
| CALC-033..036 | calculation | `domain/ltv.py::cohorts`, `ltv`, `cac`, `repeat_label`, `payback_month` | `test_cohorts_cover_every_buyer_and_stay_immature`; GV-035, GV-036, GV-037 |
| CALC-106 | calculation | `domain/ltv.py::due_date`, `repurchase_rate` | `test_replenishment_cycle_due_list_and_settings` |
| REQ-100 | requirement | `/ltv` | `api/tests/customers/test_customers_api.py` |
| REQ-053, REQ-171 | requirement | `/cohorts` | `test_customers_api.py` |
| REQ-055, REQ-172 | requirement | `/repeat` | `test_customers_api.py` |
| REQ-101 | requirement | `/replenishment`, cycles | `test_customers_api.py` |

Golden vectors run in `api/tests/golden/test_vectors.py`.

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `profit` | `app.profit.service.report`, `app.profit.domain` | order-grain book, scope, period |
| in | `reporting` | `app.customers.service.facts.history` | report catalogue |

## Background jobs
None. Order facts are rebuilt per request.

## Tests
- Unit and API: `api/tests/customers/`
- Golden vectors: `api/tests/golden/` (CALC-033..036, CALC-084)
- Layer rules: `api/tests/architecture/test_layers.py`
