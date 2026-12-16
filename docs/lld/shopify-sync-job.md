# LLD: `Shopify sync job`

Written from the code at the commit below, not from memory: every box names a real module and
function. Spec: `docs/05_Engineering_Specification.md` §4.1-§4.2 (normalisation), §7.1 (job state
machine; see the divergence notes in §3 below). Contract: `integration/connector_contracts.md`
CON-05. Operator view: `docs/runbooks/local-shopify.md` §2 and §6.

| | |
|---|---|
| Trigger | HTTP `POST /api/v1/connectors/shopify/{connector_id}/sync` ("Sync now", 202); sync worker schedule tick (`app.ingestion.worker::schedule`, every 300 s looks up connectors due per `sync_interval_minutes`, default 360 = 6 h); a Shopify webhook that sets `ing.connector.sync_due` makes a connector due on the next tick. Worker CLI: `uv run python scripts/run_sync_worker.py [--once] [--poll-seconds N]` |
| Contexts | ingestion `ing` (owner), ledger `ledger` (via `app.ledger.service.writer`), costing `cost` and inventory `inv` (catalogue / snapshots written by `ingestion/repo/normalize.py`), workspace `ws` (RBAC, store), platform `platform` (audit) |
| Register IDs | REQ-123 (Shopify sync, worker; test markers), CON-05 (Shopify Admin GraphQL, read), CALC-092 (inventory pools in `shopify_normalize.py::inventory`); work packages WP-12 (sync, worker), WP-35 (normaliser) |
| Last verified against code | `9eb3efa`, 2026-12-16; tests and fixes 2026-12-17 |

Settings (`api/src/app/settings.py`, env prefix `RCI_`): `sync_runner` `inline` (default) or
`worker`; `sync_interval_minutes` 360 (15..10080); `sync_timeout_seconds` 600 (60..21600);
`env` / `secrets_backend` gate the credential adapter (`devfile` + `local` only today).

## 1. Module call graph
```
A. Manual request (both runners)
api/src/app/ingestion/api/shopify.py::start_sync                    (POST .../{id}/sync, 202)
  deps: platform/http/deps.py::selected_workspace, ::csrf_protected, ::database
  -> ingestion/service/connections.py::start_sync(db, settings, ws, actor, trace, id, run_later)
       -> ingestion/service/shopify.py::connection(write=True, lock=True)
            -> ingestion/repo/connectors.py::get                    (SELECT ... FOR UPDATE)
            -> ingestion/service/shopify.py::authorize
                 -> app.workspace.service.rbac::permitted           ("connectors.manage", country:<cc>)
                 -> ingestion/repo/connectors.py::demo_mode         (403 DEMO_READ_ONLY)
       -> ingestion/repo/sync_jobs.py::fail_interrupted             (queued_at older than max(900, timeout+300) s)
       -> ingestion/repo/sync_jobs.py::has_active                   (409 SHOPIFY_SYNC_ACTIVE)
       -> ingestion/repo/sync_jobs.py::insert_manual                (params requested_by, trigger=manual)
       -> connections.py::_audit -> app.platform.audit::append_audit  ("shopify.sync_queued")
       -> settings.sync_runner == "worker": return {state: queued, runner: worker}
       -> else run_later(run_sync, ...)  = fastapi BackgroundTasks.add_task (runs after the response)

B. Worker loop  (scripts/run_sync_worker.py::main -> app.ingestion.worker::main -> ::run)
app/ingestion/worker.py::run                                         (one tick per poll_seconds, default 5 s)
  -> ingestion/repo/sync_jobs.py::fail_stale(db, worker.py::stale_seconds)
       -> SQL ing.fail_stale_sync_jobs(interval)                     (SECURITY DEFINER, 0024)
  -> worker.py::schedule        (on --once or every SCHEDULE_EVERY_SECONDS = 300)
       -> ingestion/repo/sync_jobs.py::due_connectors -> SQL ing.due_sync_connectors(interval)
       -> ingestion/repo/sync_jobs.py::insert_scheduled              (ON CONFLICT DO NOTHING)
       -> app.platform.audit::append_audit                           ("shopify.sync_scheduled", actor NULL)
  -> ingestion/repo/sync_jobs.py::claim -> SQL ing.claim_sync_job()  (FOR UPDATE SKIP LOCKED)
  -> worker.py::run_job
       -> no params.requested_by: sync_jobs.py::fail_no_requester + append_audit ("shopify.sync_failed")
       -> else ingestion/service/shopify.py::run_sync
       -> ingestion/repo/sync_jobs.py::outcome                       (log state / error code only)

C. Execution (inline background task or worker)
ingestion/service/shopify.py::run_sync(db, settings, ws, user, connector_id, job_id, trace)
  asyncio.timeout(settings.sync_timeout_seconds)
  -> shopify.py::connection(write=True) ; repo/sync_jobs.py::mark_running
  -> shopify.py::probe
       -> ingestion/service/credentials.py::load_credentials         (credential_ref -> devfile envelope)
       -> ingestion/connectors/shopify/client.py::ShopifyClient.__init__ (shop_domain, API_VERSION 2026-07)
       -> client.py::ShopifyClient.probe -> ::query(queries.PROBE)
            -> ::access_token (offline token, or client_credentials exchange cached until expiry-60 s)
            -> ::_request  (HTTPS POST, no redirects, 15 s socket timeout, 8 MiB cap, API-version header check)
       -> country check vs connector config (SHOPIFY_COUNTRY_MISMATCH)
  -> shopify.py::connection(lock=True) ; status check ; shopify.py::update_config
       -> ingestion/repo/connectors.py::update_config                (shop name, currency, tz, scopes)
  -> for product / variant / inventory_item (+ per item inventory_level):
       shopify.py::pages(client, queries.<OP>, root)                 (cursor loop, max 2000 pages)
       -> shopify.py::record_page  (one transaction per page)
            -> shopify.py::connection ; status/kill_switch check (CONNECTOR_PAUSED)
            -> shopify.py::safe_record -> ::_money, ::_text           (allow-list, Level 1 only)
            -> repo/raw_payloads.py::claim_receipt                    (ing.raw_receipt ON CONFLICT DO NOTHING)
            -> repo/raw_payloads.py::insert                           (ing.raw_payload)
            -> repo/sync_jobs.py::add_produced                        (produced_raw_count, params.stream)
  -> orders: search = updated_at >= sync_cursor, or created_at >= today-60 d on the first run
       pages(queries.ORDERS) -> record_page("order") ; per order pages(queries.LINES) -> record_page("order_line")
  -> ingestion/repo/connectors.py::advance_cursor                     (GREATEST(cursor, newest updatedAt); sync_due=false)
  -> shopify.py::normalize_after_sync
       -> AsyncSession.run_sync(ingestion/service/shopify_normalize.py::normalize)
            -> repo/normalize.py::set_workspace
            -> shopify_normalize.py::store_for -> repo/normalize.py::connector_store
            -> shopify_normalize.py::catalogue -> repo/normalize.py::latest, ::variant_by_sku,
                 ::upsert_product, ::upsert_variant, ::add_sku_map
            -> shopify_normalize.py::inventory (CALC-092) -> repo/normalize.py::variants_by_shopify_gid,
                 ::shopify_locations, ::upsert_snapshot
            -> shopify_normalize.py::orders -> repo/normalize.py::written_orders
                 -> ingestion/domain/shopify_map.py::map_order        (pure Decimal)
                 -> app.ledger.service.writer::write_order, ::write_refund
                      -> app.ledger.repo.orders::find_header, ::insert_header, ::update_header, ::upsert_line
                      -> app.ledger.repo.events::insert_refund ; ledger revisions via writer::_record_revision
            -> repo/normalize.py::save_summary                        (normalized_at, normalize_summary)
  -> finally (own transaction): repo/sync_jobs.py::finish
       -> repo/connectors.py::record_sync_error | ::record_sync_success
       -> app.platform.audit::append_audit ("shopify.sync_succeeded" | "shopify.sync_failed", error_code only)
```
Connector lookup: `ingestion/service/registry.py::connector("shopify")` maps to
`app.ingestion.connectors.shopify.client` for routers; `service/shopify.py` imports
`ShopifyClient` directly (allowed by the registry docstring).

## 2. Sequence (happy path, retry and failure)
```mermaid
sequenceDiagram
    participant U as User / web
    participant A as api/shopify.py::start_sync
    participant S as service/connections.py::start_sync
    participant W as worker.py::run
    participant R as service/shopify.py::run_sync
    participant C as connectors/shopify/client.py::ShopifyClient
    participant N as service/shopify_normalize.py::normalize
    participant DB as Postgres

    U->>A: POST /connectors/shopify/{id}/sync (CSRF)
    A->>S: start_sync(..., background.add_task)
    S->>DB: SELECT ing.connector FOR UPDATE; permitted(); demo_mode
    alt not permitted / not found
        S-->>U: 404 NOT_FOUND
    else demo workspace
        S-->>U: 403 DEMO_READ_ONLY
    else status != connected or kill_switch
        S-->>U: 409 SHOPIFY_NOT_CONNECTED
    end
    S->>DB: fail_interrupted (old queued/running -> failed SYNC_INTERRUPTED)
    alt has_active (queued/running job exists)
        S-->>U: 409 SHOPIFY_SYNC_ACTIVE
    end
    S->>DB: INSERT ing.sync_job (queued, trigger=manual) + audit shopify.sync_queued
    alt sync_runner = worker
        S-->>U: 202 {job_id, state: queued, runner: worker}
        loop every poll_seconds
            W->>DB: ing.fail_stale_sync_jobs(max(900, timeout+300) s)
            W->>DB: ing.due_sync_connectors(sync_interval_minutes) -> insert_scheduled (every 300 s)
            W->>DB: ing.claim_sync_job() (SKIP LOCKED, state -> running)
        end
        alt params.requested_by missing
            W->>DB: failed SYNC_NO_REQUESTER + audit
        else
            W->>R: run_sync(ws, requested_by, connector, job, trace)
        end
    else sync_runner = inline (default)
        S-->>U: 202 {job_id, state: queued, runner: inline}
        S->>R: BackgroundTasks runs run_sync after the response
    end
    R->>DB: mark_running
    R->>C: probe() (load_credentials, access_token, PROBE query, scope + store checks)
    alt credentials / scope / store failure
        C-->>R: AppError (SHOPIFY_CREDENTIALS_REJECTED, CONNECTOR_SECRETS_UNAVAILABLE, SHOPIFY_WRITE_SCOPE_REJECTED, ...)
    end
    loop each page (products, variants, inventory items + levels, orders + lines)
        R->>C: query(operation, {after})
        alt HTTP 429 or GraphQL THROTTLED, attempt < 4
            C->>C: sleep max(2^(attempt+1), Retry-After<=60) s, retry same page
        else still throttled after 4 attempts
            C-->>R: 429 SHOPIFY_THROTTLED
        else 401/403 on GraphQL
            C-->>R: 403 CONNECTOR_REVOKED (no retry)
        else success
            C->>C: pace next call from throttleStatus (<= 30 s)
            R->>DB: record_page: claim ing.raw_receipt (idempotency key) + INSERT ing.raw_payload (one tx per page)
        end
    end
    R->>DB: advance_cursor (only after all pages succeeded)
    R->>N: normalize_after_sync -> normalize (catalogue, inventory, orders/refunds via ledger writer)
    alt connector not linked / store entity missing / wrong channel
        N-->>R: skipped (summary None, raw kept)
    end
    alt success
        R->>DB: finish succeeded; record_sync_success; audit shopify.sync_succeeded
    else AppError / timeout or cancel / unexpected exception
        R->>DB: finish failed <code | SYNC_INTERRUPTED | SHOPIFY_SYNC_FAILED>; record_sync_error (CONNECTOR_REVOKED -> status revoked); audit shopify.sync_failed
    end
    U->>A: GET /connectors/shopify/{id}/jobs (poll state, produced_raw_count, error_code)
```
There is no job-level automatic retry: a failed job stays failed. The next attempt is a new job,
either "Sync now" or the scheduler, which backs a connector off for
`min(max(interval, 15 min), 1 h)` after `last_error_at` (`ing.due_sync_connectors`). A revoked
connector (`status='revoked'`) is never scheduled again until reconnected.

## 3. State machine
`ing.sync_job.state` (CHECK in `0003_shopify_connections.sql`: `queued`, `running`, `succeeded`,
`failed`, `cancelled`; partial unique index `ux_shopify_sync_active` on `connector_id` where state
is `queued` or `running` = at most one active job per connector).
```
(none)  --start_sync / schedule-->            queued
queued  --claim_sync_job | run_sync.mark_running-->  running
queued  --start_sync.fail_interrupted (queued_at stale)--> failed(SYNC_INTERRUPTED)
running --run_sync ok-->                      succeeded
running --run_sync AppError / timeout / cancel / exception--> failed(<code>)
running --run_job no requester-->             failed(SYNC_NO_REQUESTER)
running --fail_stale_sync_jobs (started_at stale) | fail_interrupted--> failed(SYNC_INTERRUPTED)
```
| From | Event | Guard | To | Side effects (tables, audit) |
|---|---|---|---|---|
| (none) | `connections.py::start_sync` | permitted, not demo, `status='connected'`, no kill switch, no active job | `queued` | `ing.sync_job` (`params.requested_by`, `trigger=manual`); `platform.audit_log` `shopify.sync_queued` |
| (none) | `worker.py::schedule` | row from `ing.due_sync_connectors` (non-demo workspace, connected, no kill switch, no active job, due by interval or `sync_due`, past error back-off, has a previous requester); insert wins `ux_shopify_sync_active` | `queued` | `ing.sync_job` (`job_type='shopify.scheduled'`, `trigger=schedule`); audit `shopify.sync_scheduled` (actor NULL) |
| `queued` | `ing.claim_sync_job()` | oldest by `queued_at, id`; `FOR UPDATE SKIP LOCKED` | `running` | `started_at=now()` |
| `queued` | `run_sync` -> `sync_jobs.py::mark_running` (inline) | connection still permitted | `running` | `started_at=now()` (re-stamped in worker mode) |
| `queued`/`running` | `sync_jobs.py::fail_interrupted` (in `start_sync`) | `queued_at < now() - max(900, timeout+300) s` | `failed` | `error_code='SYNC_INTERRUPTED'` |
| `running` | `ing.fail_stale_sync_jobs(age)` (worker tick) | `started_at < now() - GREATEST(age, 15 min)` | `failed` | `error_code='SYNC_INTERRUPTED'` |
| `running` | `worker.py::run_job` | `params.requested_by` not a UUID | `failed` | `SYNC_NO_REQUESTER`; audit `shopify.sync_failed` |
| `running` | `run_sync` completes | no exception | `succeeded` | `ing.connector.last_success_at`, `last_error=NULL`, cursor advanced, normalise summary; audit `shopify.sync_succeeded` |
| `running` | `run_sync` except | `AppError` code / `TimeoutError`, `CancelledError` -> `SYNC_INTERRUPTED` / other -> `SHOPIFY_SYNC_FAILED` | `failed` | `ing.connector.last_error(_at)`; `CONNECTOR_REVOKED` also sets `status='revoked'`, `revoked_at`; audit `shopify.sync_failed` |

Terminal states: `succeeded`, `failed`, `cancelled`. States that can never be left: none is
enforced by the database; `sync_jobs.py::finish` updates by id without a `WHERE state=...` guard,
so a `run_sync` that outlives a sweep could overwrite `failed(SYNC_INTERRUPTED)`. In practice the
sweep deadline (`timeout + 300 s`, floor 15 min) is later than the `asyncio.timeout`.
`cancelled` is allowed by the CHECK but no code path sets it.

Divergence from spec §7.1: no `retrying` / `dead` states, no `next_retry_at`, no
compare-and-set transitions, no `SYNC_DEAD` alert, and revocation does not cancel queued jobs.
Retries live inside the client (throttling only) and in the scheduler back-off.

## 4. Data touched
| Table | Read / write | Key / idempotency | Lock or isolation |
|---|---|---|---|
| `ing.sync_job` | R/W | `id`; `ux_shopify_sync_active` (one queued/running per connector); `insert_scheduled` `ON CONFLICT DO NOTHING` | claim `FOR UPDATE SKIP LOCKED` (definer fn); others RLS by `app.workspace_id`; rows never deleted |
| `ing.connector` | R/W | `id` + `workspace_id`; `sync_cursor` only moves forward (`GREATEST`) | `SELECT ... FOR UPDATE` in `start_sync` and before `update_config`; RLS |
| `ing.raw_receipt` | W | PK `(connector_id, idempotency_key)`; key = sha256 of `connector:kind:id:version:content_hash` | `INSERT ... ON CONFLICT DO NOTHING`; append-only (trigger, UPDATE/DELETE revoked) |
| `ing.raw_payload` | W (sync), R (normalise, latest per `external_id` by `received_at`) | `content_hash` sha256 of canonical JSON; inserted only when the receipt is new; `pii_class='none'` CHECK | same transaction as the receipt; append-only triggers; partitioned by `received_at` |
| `ws.workspace` | R | `demo_mode` | none |
| `ws.permission_scope` | R | via `app.workspace.service.rbac::permitted` | none |
| `ws.store` | R | `connector_store` join (channel, legal entity, timezone, tax basis) | none |
| `cost.product`, `cost.product_variant` | W | `(workspace_id, internal_sku)`, `(product_id, variant_sku)` upsert | normalise transaction |
| `cost.sku_map` | R/W | `ON CONFLICT (store_id, channel_sku, valid_from) DO NOTHING`; `shopify_variant_gid` | normalise transaction |
| `inv.location_map` | R | `source='shopify_location'` by location name | none |
| `inv.stock_snapshot` | W | `ON CONFLICT (warehouse_id, variant_id, day) DO UPDATE` | normalise transaction |
| `ledger.order_header`, `ledger.order_line` | R/W | header found by external order; skipped when `raw_payload_id` equals the latest raw; lines `ON CONFLICT (order_id, external_line_id)` | normalise transaction |
| `ledger.refund_event` | W | `ON CONFLICT DO NOTHING` | normalise transaction |
| `ledger.revision` | W | written by `writer::_record_revision` | normalise transaction |
| `platform.audit_log` | W | one row per queue/schedule/finish event; `trace_id` | same transaction as the state change |

Transactions: `run_sync` opens one short transaction per step (claim/mark, metadata, each page,
cursor, normalise, finish). No transaction is held during a provider call; pages committed before
a failure stay.

## 5. Edge cases found in code
| Case | Where handled (module:function) | Behaviour |
|---|---|---|
| Second "Sync now" while one is queued or running | `service/connections.py::start_sync` (`has_active`) + index `ux_shopify_sync_active` | 409 `SHOPIFY_SYNC_ACTIVE` |
| Scheduler and a manual request race | `worker.py::schedule` (`insert_scheduled` `ON CONFLICT DO NOTHING`) | scheduled insert skipped quietly; manual wins |
| Manual insert loses the same race | `service/connections.py::start_sync` | `IntegrityError` is not caught there: generic 500 (narrow window; scheduler does not lock the connector) |
| Job left `running` by a dead worker or restarted API | `ing.fail_stale_sync_jobs` via `repo/sync_jobs.py::fail_stale`; `repo/sync_jobs.py::fail_interrupted` on the next manual request | `failed` + `SYNC_INTERRUPTED`; age floored at 15 min so a caller cannot fail live jobs |
| Inline mode has no sweeper | `service/connections.py::start_sync` (`fail_interrupted`) | stale inline jobs only clear on the next "Sync now" (runbook §2: an API restart stops a running inline sync) |
| Sync exceeds `sync_timeout_seconds` or task cancelled (SIGTERM / Ctrl+C) | `service/shopify.py::run_sync` (`asyncio.timeout`, `except (TimeoutError, CancelledError)`) | `failed` + `SYNC_INTERRUPTED`; committed pages kept; cursor not advanced, next run re-reads the same window |
| Scheduled job without a requester | `worker.py::run_job` | `failed` + `SYNC_NO_REQUESTER`; `ing.due_sync_connectors` never schedules a connector nobody synced manually |
| Requester lost permission / demo workspace | `service/shopify.py::connection` -> `::authorize` | job `failed` with `NOT_FOUND` or `DEMO_READ_ONLY` |
| Connector paused, disconnected or killed mid-sync | `service/shopify.py::run_sync` (status check under lock), `::record_page` (status + `kill_switch` per page) | `failed` + `CONNECTOR_PAUSED`; earlier pages kept |
| Revoked token / app uninstalled | `connectors/shopify/client.py::ShopifyClient._request` (401/403) | `CONNECTOR_REVOKED`; `repo/connectors.py::record_sync_error` sets `status='revoked'` so the scheduler stops |
| Refused client-credentials exchange | `client.py::ShopifyClient._request` + `::_oauth_error` | 403 `SHOPIFY_CREDENTIALS_REJECTED` with only the short OAuth code, never the body |
| Missing or mis-bound local secret; non-local env | `service/credentials.py::load_credentials` | 503 `CONNECTOR_SECRETS_UNAVAILABLE` (fails closed on workspace / shop / auth-mode mismatch) |
| Write scope granted; required read scope missing; other store answered | `client.py::ShopifyClient.probe` | `SHOPIFY_WRITE_SCOPE_REJECTED` / `SHOPIFY_SCOPE_MISSING` / `SHOPIFY_STORE_MISMATCH` |
| Store country differs from the permission scope | `service/shopify.py::probe` | 403 `SHOPIFY_COUNTRY_MISMATCH` before any record is imported |
| API version drift | `client.py::ShopifyClient.__init__`, `::_request` | `API_VERSION_UNVERIFIED` (422) / `API_VERSION_CHANGED` (502) |
| Throttling (HTTP 429 or GraphQL `THROTTLED`) | `client.py::ShopifyClient.query` | up to 4 attempts, sleep `max(2^(n+1), Retry-After clamped 1..60)`; then 429 `SHOPIFY_THROTTLED`; proactive pacing from `throttleStatus` (`(250 - available) / restoreRate`, max 30 s) |
| GraphQL `ACCESS_DENIED` / other errors / no `data` | `client.py::ShopifyClient.query` | `SHOPIFY_SCOPE_MISSING` / `SHOPIFY_QUERY_FAILED` / `SHOPIFY_RESPONSE_INVALID` |
| Response over 8 MiB, invalid JSON, network error | `client.py::ShopifyClient._request` | `SHOPIFY_RESPONSE_TOO_LARGE` / `SHOPIFY_UNAVAILABLE` |
| Pagination does not advance; more than 2000 pages | `service/shopify.py::pages` | `SHOPIFY_CURSOR_INVALID` (502); `SHOPIFY_SYNC_LIMIT` (409) |
| Replayed page or re-run sync | `service/shopify.py::record_page` + `repo/raw_payloads.py::claim_receipt` | receipt conflict -> record skipped; `produced_raw_count` counts only new rows |
| Unexpected provider field, Level 2 customer data | `service/shopify.py::safe_record` | allow-list per kind; customer id kept only as `sha256(connector_id:id)`; tags/titles truncated |
| Float-like, over-precise or non-ISO money; bad currency | `service/shopify.py::_money` | 502 `SHOPIFY_MONEY_INVALID`; valid amounts stored as 4-dp strings with currency |
| Record without id; timestamp without offset | `service/shopify.py::safe_record`, `::record_page` | 502 `SHOPIFY_RESPONSE_INVALID` |
| First sync vs incremental | `service/shopify.py::run_sync` | first run `created_at >= today - 60 d` (`read_orders` limit, DISC-10); later `updated_at >= sync_cursor`; empty run sets cursor to now - 60 d |
| Inventory level has no natural version | `service/shopify.py::run_sync` (`source_version=str(job_id)`) | one observation per sync run |
| Connector not linked to a store / store without legal entity / non-Shopify store | `service/shopify_normalize.py::store_for`, caught in `service/shopify.py::normalize_after_sync` | normalise skipped (`normalized: false` in audit), raw kept, job still `succeeded`; `POST .../normalize` replays later |
| Normalise fails for another reason | `service/shopify.py::normalize_after_sync` re-raises | job `failed`; cursor already advanced, raw kept, so the next sync does not re-fetch but `normalize` replays from raw |
| Order already written from the same raw | `service/shopify_normalize.py::orders` (`written_orders`) | skipped (`orders_unchanged`) |
| Order without lines or malformed money | `service/shopify_normalize.py::orders` around `domain/shopify_map.py::map_order` | counted `orders_invalid`, stays in raw |
| Unmapped Shopify location or inventory item | `service/shopify_normalize.py::inventory` | reported (`unmapped_locations`, `unmapped_items`), not snapshotted |
| Negative available / committed quantity | `service/shopify_normalize.py::inventory` | clamped at 0 |
| Provider error text in logs or DB | `service/shopify.py::run_sync` (`except Exception`), `worker.py::run` | only an error code / exception class name is stored or logged |

## 6. Errors
HTTP errors use the envelope from `api/src/app/errors.py`. Job errors are not HTTP responses: the
code is stored in `ing.sync_job.error_code` and `ing.connector.last_error` and returned by
`GET /connectors/shopify/{id}/jobs`; the status below is the `AppError` status raised internally.

| Code | Status | When |
|---|---|---|
| `NOT_FOUND` | 404 | connector missing or caller lacks `connectors.manage` for its country (request or job) |
| `DEMO_READ_ONLY` | 403 | workspace in demo mode |
| `CSRF_REJECTED`, `ORIGIN_REJECTED` | 403 | `platform/http/deps.py::csrf_protected` on the POST |
| `SHOPIFY_NOT_CONNECTED` | 409 | "Sync now" on a connector not `connected` or with `kill_switch` |
| `SHOPIFY_SYNC_ACTIVE` | 409 | a queued or running job exists |
| `SYNC_INTERRUPTED` | job | timeout, cancel, or swept as stale |
| `SYNC_NO_REQUESTER` | job | claimed job has no `params.requested_by` |
| `SHOPIFY_SYNC_FAILED` | job | any non-`AppError` exception inside `run_sync` |
| `CONNECTOR_PAUSED` | 409 (job) | connector paused / disconnected / killed during the sync |
| `CONNECTOR_SECRETS_UNAVAILABLE` | 503 (job) | credential envelope missing, mis-bound, or backend not `devfile` in `local` |
| `SHOPIFY_CREDENTIALS_REJECTED` | 403 (job) | token exchange refused (400/401/403 on the OAuth endpoint) |
| `SHOPIFY_AUTH_INVALID` | 502 (job) | token response without `access_token` / `expires_in` |
| `CONNECTOR_REVOKED` | 403 (job) | 401/403 on a GraphQL call; connector set `revoked` |
| `SHOPIFY_WRITE_SCOPE_REJECTED`, `SHOPIFY_SCOPE_MISSING`, `SHOPIFY_STORE_MISMATCH`, `SHOPIFY_COUNTRY_MISMATCH` | 403 (job) | probe checks |
| `API_VERSION_UNVERIFIED` / `API_VERSION_CHANGED` | 422 / 502 (job) | version other than `2026-07` |
| `SHOPIFY_THROTTLED` | 429 (job) | still throttled after 4 attempts |
| `SHOPIFY_UNAVAILABLE`, `SHOPIFY_RESPONSE_TOO_LARGE`, `SHOPIFY_QUERY_FAILED`, `SHOPIFY_RESPONSE_INVALID`, `SHOPIFY_CURSOR_INVALID`, `SHOPIFY_MONEY_INVALID` | 502 (job) | transport, size, query, shape, pagination, money validation |
| `SHOPIFY_SYNC_LIMIT` | 409 (job) | more than 2000 pages in one stream |

`CONNECTOR_NOT_LINKED`, `STORE_ENTITY_MISSING`, `STORE_CHANNEL_MISMATCH` (409 from
`shopify_normalize.py::store_for`) do not fail the job; they skip normalisation.

## 7. Tests that cover it
Markers: every test below runs under `pytest.mark.req("REQ-123")` (module `pytestmark` or
decorator), except `test_map_order_cod_cancelled_refunds_and_missing_sku`, which has no marker.
`test_sync_queue.py` and `test_sync_worker.py` also carry `pytest.mark.db`.

| Test | Covers |
|---|---|
| `api/tests/ingestion/test_sync_queue.py::test_inline_runs_the_sync_in_request` | inline runner: 202, job `succeeded` |
| `api/tests/ingestion/test_sync_queue.py::test_inline_sync_keeps_requester_and_trigger_after_the_run` | `params.requested_by` / `trigger` survive `add_produced` |
| `api/tests/ingestion/test_sync_queue.py::test_worker_mode_only_queues_and_blocks_a_second_request` | worker runner only queues; no provider call; 409 `SHOPIFY_SYNC_ACTIVE` |
| `api/tests/ingestion/test_sync_queue.py::test_jobs_without_trigger_report_null` | jobs listing for legacy rows |
| `api/tests/ingestion/test_sync_queue.py::test_list_shows_runner_and_next_sync_at` | `public_connection`: runner, interval hours, `next_sync_at` (interval / `sync_due`) |
| `api/tests/ingestion/test_sync_worker.py::test_claim_takes_oldest_queued_job_once` | `ing.claim_sync_job` claims once |
| `api/tests/ingestion/test_sync_worker.py::test_claim_order_is_oldest_first` | claim ordering |
| `api/tests/ingestion/test_sync_worker.py::test_stale_running_job_swept_to_interrupted` | `ing.fail_stale_sync_jobs`, 15-minute floor |
| `api/tests/ingestion/test_sync_worker.py::test_scheduler_picks_only_due_connectors` | `ing.due_sync_connectors` (interval, paused, killed, active, no requester, `sync_due`, error back-off) and `worker.py::schedule` (no double queue, system audit) |
| `api/tests/ingestion/test_sync_worker.py::test_once_runs_queued_job_with_requesting_user` | `worker.py::run --once` passes the requester to `run_sync` |
| `api/tests/ingestion/test_sync_worker.py::test_job_without_requester_fails` | `SYNC_NO_REQUESTER` |
| `api/tests/ingestion/test_sync_worker.py::test_main_once_and_loop_stops_on_cancel` | `worker.py::main` and loop cancellation |
| `api/tests/ingestion/test_sync_worker.py::test_functions_are_app_rw_only_and_rls_untouched` | definer functions: `app_rw` only, no PUBLIC execute, RLS intact |
| `api/tests/ingestion/test_shopify_normalize.py::test_sync_first_window_then_cursor_and_auto_normalize` | first-run 60-day window, cursor, incremental search, auto-normalise into `ledger.order_header` |
| `api/tests/ingestion/test_shopify_normalize.py::test_normalize_orders_catalogue_inventory_and_replay` | `CONNECTOR_NOT_LINKED`, catalogue, inventory, orders, replay no-op |
| `api/tests/ingestion/test_shopify_normalize.py::test_map_order_discounts_tax_shipping_and_identity` | `domain/shopify_map.py::map_order` |
| `api/tests/ingestion/test_shopify_normalize.py::test_map_order_cod_cancelled_refunds_and_missing_sku` | `map_order` refunds, cancelled, missing SKU |
| `api/tests/ingestion/test_shopify_normalize.py::test_webhooks_hmac_dedupe_gdpr_and_uninstall` | webhook path that sets `sync_due` / revokes |
| `api/tests/ingestion/test_shopify_connector.py::test_shop_domain_normalises_valid_domains`, `::test_shop_domain_rejects_urls_paths_and_other_hosts` | `shop_domain` |
| `api/tests/ingestion/test_shopify_connector.py::test_unverified_api_version_is_rejected`, `::test_request_rejects_changed_api_version` | API version pin |
| `api/tests/ingestion/test_shopify_connector.py::test_request_returns_json_over_https_post`, `::test_request_rejects_oversized_response`, `::test_other_failures_are_generic_unavailable`, `::test_invalid_json_is_unavailable_not_a_crash` | `_request` transport and limits |
| `api/tests/ingestion/test_shopify_connector.py::test_revoked_access_maps_to_connector_revoked` | `CONNECTOR_REVOKED` |
| `api/tests/ingestion/test_shopify_connector.py::test_refused_token_exchange_is_credentials_rejected` | `SHOPIFY_CREDENTIALS_REJECTED` with short OAuth code |
| `api/tests/ingestion/test_shopify_connector.py::test_http_429_carries_bounded_retry_after` | `Retry-After` clamp |
| `api/tests/ingestion/test_shopify_connector.py::test_offline_token_is_used_as_is`, `::test_client_credentials_token_is_fetched_once_and_cached`, `::test_invalid_token_response_is_rejected` | `access_token` |
| `api/tests/ingestion/test_shopify_connector.py::test_query_retries_graphql_throttling_then_succeeds`, `::test_query_retries_http_throttling`, `::test_query_gives_up_after_four_throttled_attempts`, `::test_query_does_not_retry_revocation` | throttling retry policy |
| `api/tests/ingestion/test_shopify_connector.py::test_query_error_mapping` | `ACCESS_DENIED` / query errors / no data |
| `api/tests/ingestion/test_shopify_connector.py::test_probe_rejects_write_scopes_missing_scopes_and_other_stores`, `::test_write_scope_message_names_the_granted_write_scopes`, `::test_probe_returns_shop_and_sorted_scopes`, `::test_probe_rejects_store_in_another_country` | probe checks |
| `api/tests/ingestion/test_shopify_connector.py::test_credentials_load_when_bound_to_workspace_and_store`, `::test_credentials_fail_closed_on_binding_mismatch`, `::test_credentials_fail_closed_when_secret_fields_missing`, `::test_devfile_adapter_is_local_only` | `load_credentials` |
| `api/tests/ingestion/test_shopify_connector.py::test_safe_record_keeps_only_allow_listed_fields_and_normalises_money`, `::test_safe_record_rejects_invalid_money`, `::test_safe_record_requires_an_identifier`, `::test_safe_record_inventory_level_references_and_parent` | raw-write allow-list, Level 2 stripping, money |
| `api/tests/ingestion/test_shopify_connector.py::test_pages_follow_cursors_and_reject_stuck_pagination` | `pages`, `SHOPIFY_CURSOR_INVALID` |
| `api/tests/ingestion/test_shopify_connector.py::test_public_connection_exposes_metadata_only` | no secret in the connection view |

Gaps closed 2026-12-17 (`api/tests/ingestion/test_sync_queue.py` unless noted):
- Timeout / cancel -> `SYNC_INTERRUPTED`: `test_interrupted_sync_records_sync_interrupted`. Inline
  runs fail; worker runs retry, and the job is listed as `retrying`.
- Paused, killed, disconnected, kill switch, revoked or pending_auth between the probe and the
  write, and paused between pages: `test_connection_paused_mid_sync_stops_it`.
  - It found a bug: a revoke between the probe and the write was overwritten to `connected`.
  - Fixed: `run_sync` now stops on any status other than `connected`.
- `test_shopify_connector.py`:
  - `test_pages_stop_at_the_manual_sync_limit`: 2000 pages, then `SHOPIFY_SYNC_LIMIT`.
  - `test_pages_reject_a_repeated_cursor`: `SHOPIFY_CURSOR_INVALID`.
- Cursor not advanced on failure (both runners): `test_failed_sync_keeps_the_cursor`.
- `CONNECTOR_REVOKED` end to end (HTTP 401 -> `status='revoked'`, no retry, then Sync now 409):
  `test_revoked_access_mid_sync_revokes_the_connection`.
- Sync now when there is a stale job:
  - `test_sync_now_fails_a_stale_job_and_queues_a_new_one`
  - `test_sync_now_keeps_a_job_inside_its_deadline`
- Route errors:
  - `test_sync_route_hides_unknown_and_other_workspace_connections` (404)
  - `test_sync_route_is_read_only_in_a_demo_workspace` (403)
- Covered with the 2026-12-16/17 fixes:
  - the scheduler race;
  - `finish` after a sweep;
  - retries, `dead` and `SYNC_DEAD` (`test_sync_worker.py`, `test_sync_retry_policy.py`).
- CON-05 contract:
  - Cassette `api/tests/contract/CON-05/cassettes/sync_small_shop.json`, replayed through the
    real client by `api/tests/contract/CON-05/test_con05_contract.py`. It checks raw rows, the
    cursor, and the ledger and stock for a linked store.
  - `api/tests/contract/scan_cassettes.py` with `test_scan_cassettes.py`.

Still open:
- The cassette scanner on its default targets flags three placeholder lines in existing docs.
  It is not wired into CI or pre-commit yet. The lines:
  - `docs/03_UI_UX_Atlas.md:2050`, a subdomain of `example.test`;
  - `docs/05_Engineering_Specification.md:236` and `docs/runbooks/local-shopify.md:136`,
    placeholder `*.myshopify.com` domains.
