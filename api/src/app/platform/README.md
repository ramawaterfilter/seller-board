# `platform` context

## Purpose
Cross-cutting plumbing every context uses: the database wrapper with RLS session settings, the
append-only audit log, shared HTTP guards, health, help, and the admin diagnostics, audit-log
and privacy-request endpoints. It owns no business rules.

## Owned schema and tables
Schema `platform`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `platform.audit_log` | one row per audited action, with `trace_id` | `audit.py` | append-only, never deleted |

Privacy requests are `platform.audit_log` rows (`entity_type = 'privacy_request'`); no table.

## Layout
| Module | Notes |
|---|---|
| `database.py` | sessions, `transaction(workspace)` / `identity_transaction(user)` set the RLS GUCs; permanent SQL exception in the guard |
| `audit.py` | `append_audit`; permanent SQL exception in the guard |
| `http/deps.py` | session, CSRF, origin, rate limit, workspace selection, permission and demo-write guards (uses `app.workspace.service`) |
| `http/records.py`, `http/report_query.py` | shared router helpers |
| `health.py`, `help.py`, `diagnostics.py` | routers |
| `repo/diagnostics.py` | all SQL of `diagnostics.py` |

## Endpoints
All under `/api/v1` unless noted. Diagnostics need `users.manage` (`require_permission`).

| Method | Path | Module | Error codes |
|---|---|---|---|
| GET | `/diagnostics/jobs` | `diagnostics.py` -> `repo.diagnostics.sync_jobs` | `NOT_FOUND` |
| GET | `/diagnostics/freshness` | `diagnostics.py` -> `repo.diagnostics.store_sources`, `fx_rates_end` | `NOT_FOUND` |
| GET | `/audit-log` | `diagnostics.py` -> `repo.diagnostics.audit_entries` | `NOT_FOUND` |
| GET, POST | `/privacy-requests` | `diagnostics.py` -> `repo.diagnostics.privacy_requests` | `NOT_FOUND`, `DEMO_READ_ONLY` |
| GET | help catalogue (SCR-116) | `help.py` | |
| GET | health and readiness | `health.py` | |

## Invariants
- `platform.audit_log` rows are never deleted or updated.
- Sync jobs expose only `error_code`, never provider error text.
- A source with no rows is `MISSING`, never age 0 (CALC-013); ages are exact Decimal hours.
- The privacy 30-day clock starts at the audit row's transaction time.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| REQ-156, REQ-175 | requirement | `diagnostics.py` (SCR-114, F-L07) | `api/tests/platform/test_diagnostics.py` |
| REQ-160 | requirement | `diagnostics.py` (SCR-101, F-L11) | `test_diagnostics.py`, `test_database.py` |
| REQ-155 | requirement | `help.py` (SCR-116, F-L06) | `test_help_settings.py` |
| CALC-013 | calculation | `diagnostics.py::_source` via `app.profit.domain.calcs.freshness` | `test_diagnostics.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `workspace` | `app.workspace.service.*` | authentication and permission guards |
| out | `profit` | `app.profit.domain.calcs.freshness` | staleness status |
| in | `reporting` | `app.platform.diagnostics.STORE_SOURCES`, `_source` | data-quality bar |
| in | every context | `app.platform.audit`, `app.platform.http.deps` | audit, HTTP guards |

## Background jobs
None.

## Tests
- `api/tests/platform/`
- Layer rules: `api/tests/architecture/test_layers.py`
