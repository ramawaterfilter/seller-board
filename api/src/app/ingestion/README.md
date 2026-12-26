# `ingestion` context

## Purpose
Brings provider data in, read-only: Shopify connections and syncs (CON-05), Shopify webhooks,
the raw -> ledger normaliser, and courier / 3PL charge files (CON-32). It never writes to a
provider: connectors request read scopes only, and any granted write scope is rejected.

Work packages: WP-12 (Shopify sync, webhooks, worker), WP-35 (courier actuals, normaliser),
WP-34 (raw vs ledger reconciliation), WP-23 (manual Amazon / Walmart uploads, SCR-138).

## Owned schema and tables
Schema `ing`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `ing.connector` | one Shopify connection; `credential_ref` only, never a secret | `repo/connectors.py` | revisioned |
| `ing.raw_receipt`, `ing.raw_payload` | idempotency claim + allow-listed provider record | `repo/raw_payloads.py` | append-only, content-hash idempotent |
| `ing.sync_job` | the sync queue (manual and scheduled) | `repo/sync_jobs.py` | state machine; never deleted |
| `ing.webhook_receipt`, `ing.gdpr_request` | webhook dedupe; GDPR topics due in 30 days | `repo/webhooks.py` | append-only; `handled_at` set once |
| `ing.courier_file`, `ing.courier_invoice`, `ing.courier_charge` | courier files, footing, matched charges | `repo/courier.py` | file sha256 idempotent; charges revisioned |
| `ing.upload_batch`, `ing.upload_record` | one committed marketplace CSV per store and its normalised rows (SCR-138) | `repo/uploads.py` | batch `committed` -> `undone`; rows never deleted |
| `ing.settlement`, `ing.fee_coverage` | uploaded deposits (never sales or profit); fee-completeness attestations per orders batch | `repo/uploads.py` | append-only |

Other contexts' rows go through their services: `cost.product`, `cost.product_variant`,
`cost.sku_map` (`app.costing.service.products`), `inv.stock_snapshot`
(`app.inventory.service.stock_feeds`), `ledger.fulfilment_tracking`
(`app.ledger.service.records`); ledger orders and refunds through `app.ledger.service.writer`.

Migrations: `0003_shopify_connections.py`, `0013_courier_actuals.py`, `0020_shopify_normalize.py`,
`0024_sync_worker.py` (SECURITY DEFINER queue functions `ing.due_sync_connectors`,
`ing.fail_stale_sync_jobs`, `ing.claim_sync_job`), `0038_marketplace_uploads.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `shopify_map.py`, `uploads.py` | Shopify order -> ledger facts; upload CSV parsing, validation and facts; pure Decimal |
| `repo/` | `connectors.py`, `raw_payloads.py`, `sync_jobs.py`, `webhooks.py`, `courier.py`, `normalize.py`, `uploads.py` | all SQL for this context (`normalize.py` and `uploads.py` are sync, for `run_sync`) |
| `service/` | `connections.py`, `shopify.py`, `shopify_normalize.py`, `webhooks.py`, `courier.py`, `credentials.py`, `registry.py`, `uploads.py` | use cases, audit, sync, raw-write allow-list |
| `api/` | `shopify.py`, `webhooks.py`, `courier.py`, `uploads.py`, `schemas.py` | thin routers |
| `connectors/` | `shopify/` (client, queries), `courier/` (parse) | provider adapters, no SQL |
| `worker.py` | sync worker entry (`scripts/run_sync_worker.py`) | claims and schedules jobs |

Connector registry: `service/registry.py` maps a provider name to its module under
`connectors/` (lazy import); a new provider is one folder plus one line there. Routers reach
connector facts only through it. Route handler names are the OpenAPI operationIds: do not
rename them. `api/schemas.py` pins `ImportBody.__module__` so its OpenAPI schema name stays
`app__ingestion__api__courier__ImportBody`.

## Endpoints
All under `/api/v1`. Shopify routes need `connectors.manage` for the connection's country
(otherwise 404); writes are refused in demo workspaces (403 `DEMO_READ_ONLY`).

| Method | Path | Service call | Error codes |
|---|---|---|---|
| GET, POST | `/connectors/shopify` | `connections.list_all`, `connections.create` | `SHOPIFY_ALREADY_ADDED` |
| POST | `/connectors/shopify/{id}/check` | `connections.check` | `REVISION_CONFLICT`, `SHOPIFY_COUNTRY_MISMATCH`, `CONNECTOR_REVOKED` |
| POST | `/connectors/shopify/{id}/sync` | `connections.start_sync` | `SHOPIFY_NOT_CONNECTED`, `SHOPIFY_SYNC_ACTIVE` |
| GET | `/connectors/shopify/{id}/jobs` | `connections.jobs` | `NOT_FOUND` |
| POST | `/connectors/shopify/{id}/state`, `/store` | `connections.change_state`, `connections.link_store` | `REVISION_CONFLICT`, `STORE_*` |
| POST | `/connectors/shopify/{id}/normalize` | `connections.normalize_now` | `CONNECTOR_NOT_LINKED` |
| GET | `/connectors/shopify/{id}/reconciliation` | `connections.reconciliation` | |
| GET, POST | `/connectors/shopify/{id}/gdpr[/{request_id}/handled]` | `connections.gdpr_requests`, `connections.gdpr_handled` | `NOT_FOUND` |
| POST | `/webhooks/shopify/{id}` | `webhooks.check_delivery`, `webhooks.receive` | `WEBHOOK_INVALID`, `WEBHOOK_TOO_LARGE`, `WEBHOOK_UNVERIFIED` |
| POST | `/courier/imports` | `courier.upload` | `VALIDATION_ERROR`, `FILE_ALREADY_IMPORTED` |
| GET, PATCH | `/courier/charges[/{charge_id}]` | `courier.charges`, `courier.review` | `REVISION_CONFLICT`, `VALIDATION_ERROR` |
| GET | `/courier/status` | (router) | |
| GET | `/marketplace-uploads/templates/{report_type}?example=` | `uploads.template` | |
| GET | `/marketplace-uploads`, `/marketplace-uploads/reconciliation` | `uploads.overview`, `uploads.reconciliation` | |
| POST | `/marketplace-uploads` (`validate_only` \| `commit`; optional `account` narrows an Amazon All Orders report; the Amazon transaction report is accepted for every type, fees may be store-level) | `uploads.import_file` | `IMPORT_TOO_LARGE`, `IMPORT_FORMAT`, `IMPORT_COLUMNS`, `IMPORT_HAS_ERRORS` (row codes incl. `IMPORT_CONFLICT`, `IMPORT_CURRENCY`), `IMPORT_NOTHING_NEW`, `PERIOD_CLOSED`, `STORE_ENTITY_MISSING` |
| POST | `/marketplace-uploads/batches/{id}/undo` (users.manage) | `uploads.undo_batch` | `IMPORT_DEPENDENTS`, `INVALID_STATE_TRANSITION` |
| POST | `/marketplace-uploads/batches/{id}/fee-coverage` | `uploads.confirm_fee_coverage` | `VALIDATION_ERROR`, `INVALID_STATE_TRANSITION` |

Courier routes answer 404 while `RCI_COURIER_ACTUALS` is off (F-D16 CONDITIONAL).
Marketplace-upload reads need `costing.read`, upload / commit / fee coverage `costing.write`,
undo additionally `users.manage`; see `docs/runbooks/marketplace-uploads.md`.

## Invariants
- Read-only: Shopify scopes are checked at probe; a write scope fails the connection.
- Secrets: `credential_ref` only (`service/credentials.py`, local devfile backend); provider
  bodies and errors are never persisted or logged (sync errors keep a code only).
- Raw-write allow-list (`service/shopify.py::safe_record`): no Level 2 customer fields; the
  customer id is kept as a salted hash. Money is a 4-dp string with its currency.
- `ing.raw_payload` is append-only; the idempotency key covers connector, object, version and
  content hash, so a replayed page writes nothing.
- One active sync per connector; a sync is bounded by `sync_timeout_seconds` and ends
  `SYNC_INTERRUPTED` on timeout or cancel.
- Webhooks: HMAC verified before any write; only topic and ids are stored.
- Courier charges never drop: unmatched rows stay on the store as unallocated cost.
- Marketplace uploads: `validate_only` writes nothing (not even audit); a commit re-validates,
  any row error blocks the whole file, identical records are skipped, a changed record under an
  existing source id is `IMPORT_CONFLICT`. Facts go through the raw-first writer under the
  store's hidden upload connector; undo posts compensating facts (never deletes) and flips the
  batch to `undone`. Settlement deposits never enter sales or profit.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| REQ-123 | requirement | Shopify sync, webhooks, worker | `api/tests/ingestion/test_shopify_*.py`, `test_sync_queue.py`, `test_sync_worker.py` |
| REQ-092, REQ-183 | requirement | courier import and matching | `test_courier_api.py`, `test_courier_parse.py` |
| CALC-105, CALC-104 | calculation | courier actuals (GV-117, GV-118) | `test_courier_api.py` |
| CALC-092 | calculation | `service/shopify_normalize.py::inventory` | `test_shopify_normalize.py` |

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `ledger` | `app.ledger.service.writer` | orders and refunds from raw |
| out | `workspace` | `app.workspace.service.rbac.permitted` | connection permission scope |
| out | `platform` | `app.platform.audit.append_audit`, `app.platform.http.deps` | audit, HTTP guards |

## Background jobs
`worker.py` (run by `scripts/run_sync_worker.py`): sweeps stale jobs, queues scheduled syncs
for due connectors, claims one job (`FOR UPDATE SKIP LOCKED` in `ing.claim_sync_job`) and runs
`service/shopify.py::run_sync`. Inline runner (local default) runs the job after the response.

## Tests
- Unit and API: `api/tests/ingestion/`
- Layer rules: `api/tests/architecture/test_layers.py`
