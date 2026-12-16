# `alerts` context

## Purpose
Turns current data into alerts (SCR-076) under configurable rules (SCR-077): each enabled rule
produces findings, CALC-043 dedup decides what is raised, and open alerts whose condition has
cleared are resolved automatically. In-app delivery is immediate; e-mail is recorded as not
configured until a sender exists. Ad alerts are spend-only (`AD_SPEND_MISSING`,
`AD_SPEND_SPIKE`).

Work package: WP-17.

## Owned schema and tables
Schema `alert`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `alert.alert_rule` | a workspace's override of an engine default rule | `repo/rules.py` | revisioned (no row = default) |
| `alert.alert` | one raised alert (open until resolved) | `repo/alerts.py` | resolved once, revisioned |

Also read by SQL in `repo/signals.py`: `inv.purchase_order`, `ads.ad_spend_day` (spend only),
`ws.store` + `ledger.order_header`, `ing.courier_charge`; and `ws.workspace`, `ws."user"`,
`ws.permission_scope`, `cost.product_variant` for the list views.

Migration: `api/alembic/versions/0016_moneyback_alerts.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `engine.py` | rule defaults, dedup hash, dedup and escalation (pure) |
| `repo/` | `alerts.py`, `rules.py`, `signals.py` | all SQL for this context |
| `service/` | `checks.py`, `alerts.py`, `rules.py` | findings, transactions, audit |
| `api/` | `routes.py`, `schemas.py` | thin router |

Route handler names are the OpenAPI operationIds: do not rename them. `api/schemas.py` pins
`__module__` on `RulePatch` so its module-qualified OpenAPI schema name stays stable.

## Endpoints
All under `/api/v1`. Reads need `profit.read`; writes `alerts.manage`.

| Method | Path | Service call | Error codes |
|---|---|---|---|
| POST | `/alerts/run` | `alerts.run_checks` | `VALIDATION_ERROR` |
| GET | `/alerts` | `alerts.list_alerts` | |
| POST | `/alerts/{alert_id}/resolve` | `alerts.resolve` | `NOT_FOUND`, `REVISION_CONFLICT` |
| POST | `/alerts/resolve-all` | `alerts.resolve_all` | |
| GET | `/alert-rules` | `rules.list_rules` | |
| PATCH | `/alert-rules/{rule_type}` | `rules.update_rule` | `NOT_FOUND`, `NO_CHANGES`, `VALIDATION_ERROR`, `REVISION_CONFLICT` |

## Invariants
- At most one open alert per dedup hash (unique index; insert `ON CONFLICT DO NOTHING`).
- Excluded products and stores of a rule never raise; every run and write appends
  `platform.audit_log` in the same transaction.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-043 | calculation | `domain/engine.py::dedup`, `service/checks.py::run` | `api/tests/golden/test_vectors.py` |
| REQ-069, REQ-070 | requirement | `api/routes.py` | `api/tests/moneyback/test_exceptions_api.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `profit` | `app.profit.service.report` | scope, profit book (COGS missing, unclassified fees) |
| out | `inventory` | `app.inventory.service.planner` | out-of-stock and reorder findings |
| out | `platform` | `app.platform.audit`, `app.platform.http` | audit, HTTP guards |

## Background jobs
None yet. Checks run on request (`POST /alerts/run`); a scheduled run arrives with the worker
(M9).

## Tests
- API: `api/tests/moneyback/test_exceptions_api.py`
- Golden vectors: `api/tests/golden/` (CALC-043)
- Layer rules: `api/tests/architecture/test_layers.py`
