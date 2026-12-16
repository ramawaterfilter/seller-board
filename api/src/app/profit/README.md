# `profit` context

## Purpose
Computes profit on read: ledger facts, posted B2B documents, costs and expenses become one
"book" of converted cells, which the tiles, P&L (compat and CM), product / region / order
tables, trends, lineage drawer, channel & entity mix and targets read. It stores only targets;
every figure is recomputed from the ledger, so it never drifts from its sources.

Work packages: WP-08, WP-32, WP-34 (reports, lineage), WP-07 (refunds report), WP-10 / WP-13 /
WP-35 (expenses, fulfilment, returns in the book), WP-31 (B2B in the book), WP-36 (mix,
targets).

## Owned schema and tables
Schema `profit`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `profit.target` | monthly target per metric x scope x version | `repo/targets.py` | upserted under a revision check, never deleted |
| `profit.target_lock` | an approved (read-only) version of a fiscal year | `repo/targets.py` | append-only |

Read (never written): `ledger.*`, `cost.*` profiles and batches, `ws.store` / `ws.currency_rate`,
`ads.ad_spend_day`, `ing.courier_charge`, and B2B only through `b2b.v_posted_sales_fact`.

Migrations: `api/alembic/versions/0023_targets.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `pnl.py`, `calcs.py` | pure Decimal logic (`Components`, compat / CM lines, metrics) |
| `repo/` | `read.py` (ledger aggregates, scope, FX rates), `b2b.py`, `refunds.py`, `lineage.py`, `mix.py`, `targets.py` | all SQL for this context |
| `service/` | book: `book.py` (`build_book`, B2B, expenses), `fulfilment.py` (courier actuals, shipping / pick & pack / payment-fee estimates, returns), `cells.py` (`Cell`, `Book`, `total`), `fx.py` (`Fx`), `periods.py` (today, periods, tiles); `report.py` (scope, products, and the public facade); views: `views.py`, `details.py`, `trends.py`, `refunds.py`, `explain.py`, `mix.py`, `targets.py`; `projections.py` | transactions run in the routers' `run()` |
| `api/` | `routes.py`, `explain.py`, `mix.py`, `refunds.py`, `targets.py`, `schemas.py`, `common.py` | thin routers |

Other contexts import `app.profit.service.report` (`context`, `build_book`, `total`,
`resolve_period`, `products`, `today_in`, ...), `service.projections` and `domain.*`; keep those
names exported from `report.py`. `report.context()` resolves `today_in` in `report`, so tests
monkeypatch `report.today_in`. Route handler names are the OpenAPI operationIds: do not
rename them. `api/schemas.py` pins `ImportBody.__module__` (OpenAPI schema
`app__profit__api__targets__ImportBody`).

## Endpoints
All under `/api/v1`. Report reads need an authenticated user; stores outside the caller's
`profit.read` market scope are absent. Targets: `profit.read` reads, `costing.write` writes.

| Method | Path | Service call | Error codes |
|---|---|---|---|
| GET | `/profit/summary`, `/profit/tiles`, `/profit/pnl`, `/profit/products` | `views.*` | `VALIDATION_ERROR` |
| GET | `/profit/regions`, `/profit/order-items` | `details.*` | `VALIDATION_ERROR` |
| GET | `/profit/trends` | `trends.trends` | `VALIDATION_ERROR` |
| GET | `/profit/refunds-report` | `refunds.refunds_report` | `VALIDATION_ERROR` |
| GET | `/profit/mix` | `mix.mix` | `VALIDATION_ERROR` |
| GET | `/explain/{metric}` | `explain.drawer` | `NOT_FOUND` |
| GET | `/targets`, `/targets/progress` | `targets.grid`, `targets.progress` | `VALIDATION_ERROR`, `NOT_FOUND` |
| PUT | `/targets` | `targets.put` | `REVISION_CONFLICT`, `TARGET_VERSION_LOCKED` |
| POST | `/targets/import`, `/targets/copy-last-year`, `/targets/lock` | `targets.import_csv`, `targets.copy_last_year`, `targets.lock` | `IMPORT_COLUMNS`, `IMPORT_TOO_LARGE`, `TARGET_VERSION_LOCKED` |

## Invariants
- Decimal only; money leaves as `{"amount": "<4 dp>", "currency"}` or null; ratios 4-dp
  strings or null; zero denominators give null (GV-017, ratios of sums).
- FX (CALC-026): each amount at the rate of its store-local day, manual workspace rates first,
  rate ids returned as lineage; a missing rate flags `FX_MISSING` and nulls the money, never 0.
- Missing COGS stays null with `COGS_MISSING` (GV-018); unclassified fees stay in totals
  (GV-011).
- Refunded principal is counted once (CALC-002 / CALC-004); compat net profit equals CM net
  profit (GV-074).
- Actual courier charges replace their estimates per component, never both (CALC-105).
- Intercompany B2B is eliminated only in the consolidated view (CALC-101, GV-114).
- Store-level costs are allocated by sales share with exact conservation (CALC-023); what
  cannot be allocated is the explicit "Unallocated" row.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-001..005, CALC-010..017, CALC-050..054 | calculation | `domain/pnl.py`, `domain/calcs.py` | GV via `api/tests/golden/test_vectors.py`, `api/tests/profit/test_profit_domain.py` |
| CALC-020..024, CALC-077, CALC-091, CALC-104, CALC-105 | calculation | `service/fulfilment.py`, `service/book.py` | `api/tests/profit/test_profit_api.py` |
| CALC-026, CALC-081 | calculation | `service/fx.py`, `service/mix.py` | `test_profit_api.py`, `test_mix.py` |
| CALC-045, CALC-107, CALC-108 | calculation | `service/periods.py`, `service/views.py`, `service/targets.py` | `test_profit_api.py`, `test_targets.py` |
| CALC-095, CALC-096, CALC-099..101, CALC-110 | calculation | `service/book.py::add_b2b`, `repo/b2b.py`, `service/mix.py` | `test_mix.py` |
| CALC-111 | calculation | `repo/read.py::region_sql`, `service/cells.py::region_key` | GV-149 |
| REQ-013..016, REQ-079, REQ-117, REQ-118 | requirement | `api/routes.py` | `test_profit_api.py` |
| REQ-031 | requirement | `api/refunds.py`, free-item removal in `repo/read.py` | `test_free_item_removal.py` |
| REQ-081, REQ-178 | requirement | `api/explain.py` | `test_explain.py` |
| REQ-082 | requirement | `api/targets.py` | `test_targets.py` |
| REQ-112, REQ-181 | requirement | `api/mix.py` | `test_mix.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `b2b` | `app.b2b.service.invoices`, `credit_notes`; view `b2b.v_posted_sales_fact` | B2B sales and document references |
| out | `costing` | `app.costing.domain.rules.return_cost` | refund COGS treatment (CALC-009) |
| in | `alerts`, `customers`, `inventory`, `reporting`, `moneyback`, `b2b` | `app.profit.service.report`, `service.projections` | scope, periods, the book |
| in | `platform` | `app.profit.domain.calcs.freshness` | diagnostics |

## Background jobs
None. Everything is computed on request.

## Tests
- Unit and API: `api/tests/profit/`
- Golden vectors: `api/tests/golden/test_vectors.py`
- Layer rules: `api/tests/architecture/test_layers.py`
