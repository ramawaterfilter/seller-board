# `reporting` context

## Purpose
Turns the profit engine's numbers into deliverables: the report catalogue and its exports
(CSV / XLSX / JSON / bundle), report schedules with signed links, the cashflow view and the
journal CSV, the parallel run against hand-downloaded Sellerboard exports, and the data quality
bar. It computes no profit itself (reads `profit.service.report`) and posts nothing to an
accounting system (CON-27 is a file export; DISC-23 import formats are open).

Work packages: WP-11 (exports, schedules), WP-25 (cashflow, journal export), WP-34 (parallel
run, data quality bar).

## Owned schema and tables
Schema `rep`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `rep.export` | one rendered report file, kept 30 days | `repo/exports.py` | append-only, expires |
| `rep.report_schedule` | a recurring export, hashed signed-link token | `repo/schedules.py` | revisioned, soft-deleted |
| `rep.cash_entry` | manual cash items (opening, investment, loan, dividend, other) | `repo/finance.py` | revisioned, soft-deleted |
| `rep.gl_account_map` | P&L line -> GL account for the journal | `repo/finance.py` | upserted, revisioned |
| `rep.parallel_run`, `rep.parallel_run_import`, `rep.parallel_run_value`, `rep.parallel_run_tolerance`, `rep.parallel_run_result` | parallel run, uploaded exports, their values, tolerances, comparison results | `repo/parallel_run.py` | results appended per comparison (latest set current); a passed run is closed |

Also read by SQL in `repo/`: `ws.workspace` timezone, `inv.purchase_order(_line)` (goods
outflow), and for the quality bar `ledger.fee_event`, `ing.courier_charge`, `ads.ad_spend_day`
(spend only), `ing.raw_payload`, `inv.location_map`, `ws.store`.

Migrations: `api/alembic/versions/0017_reporting.py`, `0022_parallel_run.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `finance.py`, `parallel_run.py` | pure Decimal logic (cash step, forecast, export parsing, compare, exit criteria) |
| `repo/` | `exports.py`, `schedules.py`, `finance.py`, `parallel_run.py`, `quality.py` | all SQL for this context |
| `service/` | `exports.py`, `schedules.py`, `finance.py`, `cashflow.py`, `catalogue.py`, `files.py`, `parallel_run.py`, `quality.py` | transactions, audit, report building and rendering |
| `api/` | `exports.py`, `schedules.py`, `finance.py`, `parallel_run.py`, `quality.py`, `routes.py` (aggregator), `schemas.py`, `common.py` | thin routers |

`app.main` includes `api/routes.py` (exports, schedules, finance in that order), then
`api/parallel_run.py` and `api/quality.py`. Route handler names are the OpenAPI operationIds:
do not rename them. `api/schemas.py` pins `__module__` on `RunBody`, `ImportBody` and
`ParallelRunBody` (also `__qualname__` and title `RunBody`) so their module-qualified OpenAPI
schema names stay stable.

## Endpoints
All under `/api/v1`. Reads need `profit.read`; saving exports and schedules
`reports.schedule`; cash entries, account mapping and parallel-run writes `costing.write`;
`/data-quality` any signed-in user (store scope applies).

| Method | Path | Service call | Error codes |
|---|---|---|---|
| GET | `/reports` | `catalogue.REPORTS` | |
| GET | `/reports/{code}/export` | `exports.stream` | `NOT_FOUND`, `VALIDATION_ERROR` |
| POST | `/reports/{code}/run` | `exports.run` | `NOT_FOUND`, `VALIDATION_ERROR` |
| GET | `/exports`, `/exports/{export_id}` | `exports.history`, `exports.get` | `NOT_FOUND` |
| GET | `/exports/shared/{token}` | `exports.shared` (no session) | `NOT_FOUND` |
| GET, POST | `/report-schedules` | `schedules.list_schedules`, `schedules.create` | `VALIDATION_ERROR` |
| PATCH, DELETE | `/report-schedules/{schedule_id}` | `schedules.update`, `schedules.delete` | `NO_CHANGES`, `NOT_FOUND`, `REVISION_CONFLICT` |
| POST | `/report-schedules/{schedule_id}/renew-link` | `schedules.renew_link` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| POST | `/report-schedules/run-due` | `schedules.run_due` | |
| GET | `/finance/cashflow` | `finance.cashflow_view` | |
| POST, DELETE | `/finance/cashflow/entries[/{entry_id}]` | `finance.add_entry`, `finance.delete_entry` | `REVISION_CONFLICT` |
| GET, PUT | `/finance/accounts` | `finance.accounts`, `finance.map_accounts` | `VALIDATION_ERROR` |
| GET | `/finance/accounting-export` | `finance.journal_csv` | |
| GET, POST | `/parallel-runs[/{run_id}]` | `parallel_run.list_runs`, `create_run`, `get_run` | `NOT_FOUND`, `PARALLEL_RUN_B2B` |
| POST | `/parallel-runs/{run_id}/imports`, `/compare` | `parallel_run.import_export`, `compare_run` | `PARALLEL_RUN_CLOSED` |
| GET, PATCH | `/parallel-runs/{run_id}/results[/{result_id}]` | `parallel_run.results`, `explain` | `NOT_FOUND` |
| POST | `/parallel-runs/{run_id}/sign-off` | `parallel_run.sign_off` | `SECOND_PERSON_REQUIRED`, `REVISION_CONFLICT`, `EXIT_CRITERIA_NOT_MET` |
| GET, PUT | `/parallel-run-tolerances` | `parallel_run.tolerances`, `set_tolerance` | `VALIDATION_ERROR` |
| GET | `/data-quality` | `quality.data_quality` | |

## Invariants
- Money on the wire is a 4-dp string with its currency or null (`api/common.py`,
  `api/parallel_run.py`); missing money is null, never 0 (quality bar, journal lines).
- Signed-link tokens are stored as sha256 only and shown once; the link serves the latest
  export of an enabled, unexpired schedule and is audited.
- Every write appends `platform.audit_log` in the same transaction; `validate_only` parallel-run
  imports write nothing, not even audit.
- Parallel-run sign-off needs a second person (403 `SECOND_PERSON_REQUIRED`) and met exit
  criteria; comparisons are in the store's own currency (no FX).
- The journal export is balanced per month and store against a clearing account; a month with
  missing COGS, FX or profile is marked unavailable instead of exported partially.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-073 | calculation | `service/cashflow.py::monthly`, `domain/finance.py` | `api/tests/reporting/test_reporting_api.py` |
| CALC-051 | calculation | `service/parallel_run.py::compare_run`, `domain/parallel_run.py` | `api/tests/reporting/test_parallel_run_api.py`, `test_parallel_run_domain.py` |
| REQ-150, REQ-151, REQ-152 | requirement | `api/exports.py`, `api/schedules.py` | `test_reporting_api.py` |
| REQ-153, REQ-154 | requirement | `api/finance.py` | `test_reporting_api.py` |
| REQ-083 | requirement | `api/parallel_run.py` | `test_parallel_run_api.py` |
| REQ-081, REQ-169, REQ-175 | requirement | `api/quality.py` (SCR-130, F-B14) | `test_data_quality.py` |

Golden vectors of `domain/finance.py` run in `api/tests/golden/test_vectors.py`.

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `profit` | `app.profit.service.report`, `app.profit.domain.pnl` / `calcs` | scope, period, profit book, compat lines |
| out | `customers`, `inventory` | `app.customers.service.facts`, `app.inventory.service.planner` | catalogue reports |
| out | `platform` | `app.platform.audit`, `app.platform.http`, `app.platform.diagnostics` | audit, HTTP guards, CALC-013 source freshness |

## Background jobs
None yet. Due schedules run on request (`POST /report-schedules/run-due`); a worker takes over
in M9.

## Tests
- Unit and API: `api/tests/reporting/`
- Layer rules: `api/tests/architecture/test_layers.py`
