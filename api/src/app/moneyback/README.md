# `moneyback` context

## Purpose
Finds what may be owed back from the workspace's own data (lost / damaged stock, refunds
whose item never came back, courier weight overcharges) and tracks the claims and credits
recorded against them. Claims are manual records: nothing is sent to a 3PL, courier or
marketplace, and credits are not booked into the P&L (they reach the ledger through
settlements).

Work package: WP-16 (SCR-070..SCR-073).

## Owned schema and tables
Schema `mb`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `mb.reimbursement_candidate` | one possible claim, keyed by a stable `source_key` | `repo/scan.py`, `repo/candidates.py` | revisioned; frozen once claimed / ignored; open ones expire |
| `mb.claim` | a filed claim | `repo/claims.py` | revisioned |
| `mb.claim_credit` | a reimbursement received on a claim | `repo/claims.py` | append-only |

Read: `inv.stock_snapshot`, `cost.cost_batch`, `ledger.refund_event` / `order_header` /
`order_line`, `ing.courier_charge`. Migrations: `api/alembic/versions/0016_moneyback_alerts.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `claims.py` | pure Decimal logic, no I/O |
| `repo/` | `candidates.py`, `claims.py`, `scan.py` | all SQL for this context |
| `service/` | `scan.py`, `candidates.py`, `claims.py`, `common.py` | transactions, audit, wire money |
| `api/` | `routes.py`, `schemas.py` | thin router |

## Endpoints
All under `/api/v1/moneyback`. Reads need `profit.read`; writes `moneyback.write` (CSRF, demo
read-only, audit).

| Method | Path | Service call | Error codes |
|---|---|---|---|
| POST | `/scan` | `scan.run` | `VALIDATION_ERROR` |
| GET | `/candidates` | `candidates.list_candidates` | |
| PATCH | `/candidates/{candidate_id}` | `candidates.set_status` | `NOT_FOUND`, `REVISION_CONFLICT`, `CANDIDATE_LOCKED` |
| POST | `/candidates/{candidate_id}/claims` | `candidates.file_claim` | `NOT_FOUND`, `REVISION_CONFLICT`, `NOT_CLAIMABLE` |
| GET | `/claims` | `claims.list_claims` | |
| PATCH | `/claims/{claim_id}` | `claims.update` | `NO_CHANGES`, `NOT_FOUND`, `REVISION_CONFLICT`, `CLAIM_TRANSITION` |
| POST | `/claims/{claim_id}/credits` | `claims.add_credit` | `VALIDATION_ERROR`, `NOT_FOUND`, `REVISION_CONFLICT`, `CLAIM_TRANSITION` |

## Invariants
- Candidates are estimates to investigate, never booked income; values use unit COGS.
- Money is Decimal; on the wire a 4-dp string with its currency, or null.
- "Today" is the workspace timezone's date (`profit.service.report.today_in`).
- Every write appends `platform.audit_log` in the same transaction.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-044 | calculation | `domain/claims.py::realization`, `claim_status` | GV-050, `api/tests/moneyback/test_exceptions_api.py` |
| CALC-068 | calculation | `domain/claims.py::reimbursement_gap` | GV-092 |
| CALC-069 | calculation | `domain/claims.py::fee_overcharge`, `service/scan.py` | GV-094 |
| CALC-070 | calculation | `domain/claims.py::refund_without_return`, `service/scan.py` | GV-095 |
| CALC-071, CALC-040 | calculation | `domain/claims.py::lost_damaged`, `service/scan.py` | GV-096 |
| REQ-064, REQ-065, REQ-067, REQ-069, REQ-070, REQ-104 | requirement | `api/routes.py` (and alerts) | `test_exceptions_api.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `inventory` | `app.inventory.service.planner` | visible warehouses, stock reconciliation |
| out | `profit` | `app.profit.service.report` | store scope and today |
| out | `platform` | `app.platform.audit.append_audit`, `app.platform.http.deps` | audit, HTTP guards |

## Background jobs
None. A scan runs on request ("Scan now"). Amazon FBA candidates (CON-01) wait for the
Amazon connector.

## Tests
- API: `api/tests/moneyback/test_exceptions_api.py`
- Golden vectors: `api/tests/golden/test_vectors.py` (GV-050, GV-092, GV-094..GV-096)
