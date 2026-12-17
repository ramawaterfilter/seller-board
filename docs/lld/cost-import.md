# LLD: `cost import` (product cost CSV, export template, recurring COGS feeds)

Written from the code, not from memory: every box names a real module and function. Spec:
`docs/05_Engineering_Specification.md` §3.6 (product master, identifiers, shared COGS; CALC-087).
Context notes: `api/src/app/costing/README.md`.

| | |
|---|---|
| Trigger | HTTP: `GET /api/v1/cost-export`, `GET /api/v1/cost-import` (history), `POST /api/v1/cost-import` (`mode=validate_only` then `mode=commit`), `GET/POST /api/v1/cogs-feeds`, `PATCH /api/v1/cogs-feeds/{feed_id}`, `POST /api/v1/cogs-feeds/{feed_id}/run`. Caller: Products & COGS -> Import / export screen `web/src/pages/costs/CostImport/CostImport.Layout.tsx::CostImport`. No scheduler or arq task: feeds run only on "Run now". |
| Contexts | `costing` (owner), `platform` (audit, HTTP guards, RLS transaction), `profit` (reads `cost.cost_batch` on query) |
| Register IDs | WP-09; F-C06 / REQ-026 / SCR-023 (import / export); F-C07 / REQ-027 / SCR-025 (recurring feed); CALC-087 (identifier matching, GV-127); CALC-005 (bundle batches refreshed after import) |
| Last verified against code | `9eb3efa`, 2026-12-16; tests and fixes 2026-12-17 |

## 1. Module call graph
```
api/src/app/costing/api/costs.py::export                      GET /cost-export (costing.read)
  -> service/costs.py::export                                 one RLS transaction (platform/database.py::transaction)
       -> service/costs.py::export_csv                        csv.writer; _cell() prefixes ' to cells starting = + - @
            -> repo/imports.py::export_rows                   latest workspace-level batch per variant (store_id IS NULL)
  <- Response text/csv, UTF-8 BOM, Content-Disposition product-costs.csv, Cache-Control no-store

api/src/app/costing/api/costs.py::import_history              GET /cost-import (costing.read)
  -> service/costs.py::imports -> service/costs.py::import_history -> repo/imports.py::history (last 50)

api/src/app/costing/api/costs.py::run_import                  POST /cost-import, body api/schemas.py::ImportBody
  (deps: api/common.py::WRITE = platform/http/deps.py::require_permission("costing.write")
         -> csrf_protected, permitted (404), demo_mode (403 DEMO_READ_ONLY); selected_workspace)
  -> service/costs.py::import_file
       mode=validate_only: db.transaction -> session.run_sync(service/costs.py::run_import)   no audit
       mode=commit:        service/records.py::write(fn=run_import, action "cost_import.committed")
                             -> session.run_sync(service/costs.py::run_import)
                             -> platform/audit.py::append_audit                         same transaction
  service/costs.py::run_import
       -> size guard (MAX_BYTES = 1_000_000), csv.DictReader, required columns
       -> service/costs.py::_variants -> repo/imports.py::identifiers                    CALC-087 lookup
       -> per row: formula check, match, date.fromisoformat, Decimal 4-dp, currency
       -> hashlib.sha256(content)                                                       idempotency key
       -> repo/imports.py::applied_batches                                              already applied?
       -> repo/imports.py::insert_batch            (one cost.cost_batch per valid row, method 'period')
       -> service/costs.py::refresh_bundles_for -> service/costs.py::recompute_bundle   CALC-005
            -> repo/bundles.py::{bundles_containing, retire_derived, components, cost_days, cost_at, insert_derived}
            -> domain/rules.py::bundle_unit_cost
       -> repo/imports.py::record_import           (cost.import_batch, UNIQUE (workspace_id, file_sha256))

api/src/app/costing/api/costs.py::feeds / add_feed / patch_feed      GET, POST, PATCH /cogs-feeds
  -> service/feeds.py::list_feeds -> repo/feeds.py::list_feeds
  -> service/feeds.py::add   -> asyncio.to_thread(service/feed_fetch.py::check_url)
                             -> service/records.py::write(repo/feeds.py::insert, "cogs_feed.created")
  -> service/feeds.py::patch -> check_url (when url changes)
                             -> service/records.py::write(repo/feeds.py::update, "cogs_feed.updated")

api/src/app/costing/api/costs.py::run_feed                    POST /cogs-feeds/{feed_id}/run
  -> service/feeds.py::run_now
       -> repo/feeds.py::get                                  404 / 409 FEED_PAUSED
       -> asyncio.to_thread(service/feed_fetch.py::fetch)
            -> service/feed_fetch.py::check_url               https, no userinfo, port 443, every DNS answer is_global
            -> urllib.request opener with _NoRedirect, timeout 10 s, read MAX_BYTES + 1, utf-8 decode
       -> service/records.py::write(service/costs.py::run_import(mode "commit", source "feed"), "cogs_feed.applied")
       -> repo/feeds.py::record_run                           last_run_at, last_status ('ok' | error code), last_rows, last_errors

Profit pick-up (read time, no projection to refresh):
api/src/app/profit/repo/read.py::line_aggregates              LATERAL: latest cost.cost_batch with
                                                              receipt_date <= order local day (store tz), store-specific first
api/src/app/profit/repo/read.py::refund_aggregates            receipt_date <= coalesce(order day, refund day)  (CALC-009 restoration)
api/src/app/costing/repo/products.py::list_with_cogs          coverage: units_missing where no batch <= order day
```

## 2. Sequence (happy path, retry and failure)
```mermaid
sequenceDiagram
    participant C as web CostImport.Layout.tsx::CostImport
    participant A as api/costs.py::run_import
    participant S as service/costs.py::import_file / run_import
    participant W as service/records.py::write
    participant R as repo/imports.py
    participant DB as Postgres (RLS app.workspace_id)
    C->>A: POST /cost-import {mode: validate_only, file_name, content}
    A->>A: ImportBody (extra=forbid, content <= 1,000,000 chars), require_permission costing.write, CSRF, demo
    A->>S: import_file(mode=validate_only)
    S->>R: identifiers(ws)
    R->>DB: SELECT variant_sku / channel_sku / shopify_variant_gid (read-only transaction)
    alt size > 1 MB or more than 5,000 data rows
        A-->>C: 422 IMPORT_TOO_LARGE (error envelope)
    else sku / receipt_date / unit_cost / currency column missing
        A-->>C: 422 IMPORT_COLUMNS (error envelope)
    else parsed
        S-->>A: {rows, valid_rows, errors[<=200]} (nothing written, no audit)
        A-->>C: 200 result; Apply enabled only if errors empty and content unchanged
    end
    C->>A: POST /cost-import {mode: commit, same content}
    A->>S: import_file(mode=commit)
    S->>W: write(fn=run_import, action cost_import.committed)
    W->>DB: BEGIN; set_config app.workspace_id
    W->>S: run_sync(run_import): re-validate every row
    alt any row error
        S-->>A: AppError 422 IMPORT_HAS_ERRORS (transaction rolled back, no audit)
        A-->>C: 422 IMPORT_HAS_ERRORS (error envelope)
    else sha256(content) already in cost.import_batch
        S->>R: applied_batches(ws, sha) -> batches
        S-->>W: {..., batches: earlier count, already_applied: true}
        W->>DB: INSERT platform.audit_log; COMMIT
        A-->>C: 200 already_applied (no new batches)
    else new file
        S->>R: insert_batch per valid row (source 'import' or 'feed')
        S->>S: refresh_bundles_for(variant) -> recompute_bundle (CALC-005)
        S->>R: record_import(ws, sha256, row_count, batches)
        W->>DB: INSERT platform.audit_log; COMMIT (one transaction)
        A-->>C: 200 {rows, valid_rows, errors: [], batches, already_applied: false}
    else concurrent commit of the same file wins first
        R->>DB: INSERT cost.import_batch violates UNIQUE (workspace_id, file_sha256)
        DB-->>W: IntegrityError, whole transaction rolled back (no batches kept)
        A-->>C: 500 INTERNAL_ERROR (generic; not mapped to already_applied)
    end
    Note over C,DB: No automatic retry. A feed retry is the user pressing "Run now" again; unchanged content returns already_applied.
```

Feed run (`service/feeds.py::run_now`): `repo/feeds.py::get` (404 `NOT_FOUND`, 409 `FEED_PAUSED`)
-> `feed_fetch.fetch` (422 `FEED_URL_INVALID` | `FEED_URL_BLOCKED` | `FEED_UNREACHABLE` |
`FEED_REDIRECT_REFUSED` | `IMPORT_TOO_LARGE` | `FEED_NOT_CSV`) -> `records.write(run_import commit)`
(422 `IMPORT_COLUMNS` | `IMPORT_HAS_ERRORS` | `IMPORT_TOO_LARGE`). Any `AppError` is caught, its code
stored by `repo/feeds.py::record_run` in a second transaction, then re-raised as 422 with that code.

## 3. State machine
Cost file (keyed by `sha256(content)` per workspace):
```
draft content --validate_only--> validated (nothing persisted)
draft content --commit, any row error--> rejected (422, nothing persisted)
draft content --commit, sha new--> applied (cost.import_batch + N cost.cost_batch)
applied --commit same content--> applied (already_applied: true, audit only)
```
| From | Event | Guard | To | Side effects (tables, audit) |
|---|---|---|---|---|
| `draft` | `POST mode=validate_only` | size, columns, rows <= 5,000 | `validated` | none (read of `cost.product_variant`, `cost.sku_map`; no audit) |
| `draft` / `validated` | `POST mode=commit` | `errors` non-empty | `rejected` | none (rolled back) |
| `draft` / `validated` | `POST mode=commit` | no errors, sha not in `cost.import_batch` | `applied` | `cost.cost_batch` (one per row), derived bundle `cost.cost_batch`, `cost.import_batch`, `platform.audit_log` `cost_import.committed` |
| `applied` | `POST mode=commit` | sha found by `applied_batches` | `applied` | `platform.audit_log` only |

Feed (`cost.cogs_feed`):
| From | Event | Guard | To | Side effects (tables, audit) |
|---|---|---|---|---|
| (none) | `POST /cogs-feeds` | `check_url` passes | `active` | `cost.cogs_feed`, audit `cogs_feed.created` |
| `active` | `PATCH active=false` | revision matches | `paused` | `cost.cogs_feed.revision + 1`, audit `cogs_feed.updated` |
| `paused` | `PATCH active=true` | revision matches | `active` | same |
| `active` | `POST /run` | fetch + import succeed | `active`, `last_status='ok'` | as "applied" above with source `feed`, audit `cogs_feed.applied`, `record_run` |
| `active` | `POST /run` | any `AppError` | `active`, `last_status=<CODE>` | `record_run` only (`last_rows` null) |

Terminal states: `applied`. States that can never be left: `applied` (`cost.import_batch` is
append-only: migration `0021_cogs_completion.sql` grants only SELECT, INSERT). Imported
`cost.cost_batch` rows stay editable / soft-deletable through the batch endpoints.

## 4. Data touched
| Table | Read / write | Key / idempotency | Lock or isolation |
|---|---|---|---|
| `cost.product_variant` | R (`identifiers`, `export_rows`) | `variant_sku` | RLS `workspace_isolation`, none |
| `cost.sku_map` | R (`identifiers`) | `channel_sku`, `shopify_variant_gid`, `ean`, `upc` | RLS, none |
| `cost.product` | R (`export_rows` title) | `id` | RLS, none |
| `cost.cost_batch` | W insert (`insert_batch`, `method='period'`, `source` 'import' / 'feed', `store_id` NULL); R (`export_rows`, profit) | no unique key on (variant, store, receipt_date); index `ix_cost_batch_lookup` | single transaction with `import_batch`; no row lock |
| `cost.cost_batch` (bundle, derived) | W soft-retire + insert (`recompute_bundle`) | per bundle variant | same transaction |
| `cost.import_batch` | R (`applied_batches`, `history`), W insert (`record_import`) | UNIQUE (`workspace_id`, `file_sha256`) | unique index is the race backstop |
| `cost.cogs_feed` | R (`get`, `list_feeds`), W (`insert`, `update`, `record_run`) | `revision` optimistic check in `update` | `record_run` in its own transaction after the import |
| `platform.audit_log` | W (`append_audit`) | `trace_id` | same transaction as the write; not written for validate_only |
| `ledger.order_header`, `ledger.order_line`, `ledger.refund_event`, `ws.store` | R (profit, coverage) | local day via `ws.store.timezone` | read at query time |

## 5. Edge cases found in code
| Case | Where handled (module:function) | Behaviour |
|---|---|---|
| Body over 1,000,000 chars, unknown field, bad mode | `costing/api/schemas.py::ImportBody` | 422 `VALIDATION_ERROR` before the service |
| Content over 1 MB (UTF-8 bytes) | `service/costs.py::run_import` | 422 `IMPORT_TOO_LARGE`, also in validate_only |
| More than 5,000 data rows | `service/costs.py::run_import` (`n > 5001`) | 422 `IMPORT_TOO_LARGE`, whole file refused |
| UTF-8 BOM from the export / Excel | `service/costs.py::run_import` (`content.lstrip("\ufeff")`) | stripped before the header is read |
| Missing required column (`comment` optional) | `service/costs.py::run_import` | 422 `IMPORT_COLUMNS` |
| Cell starting `=`, `+` or `@` | `service/costs.py::run_import` | row error `FORMULA_REJECTED` (field `*`), other checks skipped for that row; `-` is left to the amount check |
| Formula-looking values in exported SKU / title | `service/costs.py::_cell` | prefixed with `'` (covers `=`, `+`, `-`, `@`) |
| SKU / Shopify variant id matches nothing | `service/costs.py::run_import` via `_variants` | row error `UNMATCHED_IDENTIFIER` |
| Identifier shared by more than one variant (CALC-087) | `service/costs.py::run_import` via `_variants` | row error `AMBIGUOUS_MATCH`; row never applied |
| Date not `YYYY-MM-DD` | `service/costs.py::run_import` (`date.fromisoformat`) | row error `INVALID_DATE` |
| Negative, non-finite, non-numeric or more than 4 decimals | `service/costs.py::run_import` (`Decimal`, `as_tuple().exponent < -4`) | row error `INVALID_AMOUNT`; Decimal kept exact, no float |
| Currency not 3 upper-case letters | `service/costs.py::run_import` | row error `INVALID_CURRENCY` (not checked against an ISO list) |
| Comment longer than 200 chars | `service/costs.py::run_import` | truncated to 200; empty -> NULL |
| More than 200 row errors | `service/costs.py::run_import` | `errors[:200]`; `rows` counts every distinct error row |
| Commit with any row error | `service/costs.py::run_import` | 422 `IMPORT_HAS_ERRORS`, nothing written (all-or-nothing) |
| Same content committed twice (any file name) | `service/costs.py::run_import` -> `repo/imports.py::applied_batches` | 200 `already_applied: true`, earlier batch count, audit row still written |
| Two concurrent commits of the same content | `cost.import_batch` UNIQUE (`0021_cogs_completion.sql`) | loser rolls back entirely; surfaces as 500 `INTERNAL_ERROR` (no IntegrityError mapping) |
| Same SKU + date twice in one file, or a date that already has a batch | `repo/imports.py::insert_batch` (no duplicate check) | a second batch on that date is inserted; profit picks one by `receipt_date DESC LIMIT 1` (tie order undefined) |
| Imported variant is a bundle component | `service/costs.py::refresh_bundles_for` -> `recompute_bundle` | bundle batches re-derived; a date with a missing component cost gets no batch (CALC-005) |
| Edited content after a clean validation | `CostImport.Layout.tsx::CostImport` (`validated !== file.content`) | Apply button disabled until re-validated; server re-validates on commit anyway |
| Demo workspace / missing grant / CSRF | `platform/http/deps.py::require_permission` | 403 `DEMO_READ_ONLY`, 404 `NOT_FOUND`, 403 `CSRF_REJECTED` |
| Feed URL not https, userinfo, non-443 port | `service/feed_fetch.py::check_url` | 422 `FEED_URL_INVALID` (on add, patch and every fetch) |
| Feed host resolves to any non-global address | `service/feed_fetch.py::check_url` | 422 `FEED_URL_BLOCKED` (SSRF) |
| DNS failure / download error (provider detail hidden) | `service/feed_fetch.py::check_url`, `fetch` | 422 `FEED_UNREACHABLE`, generic message |
| Feed redirects | `service/feed_fetch.py::_NoRedirect.redirect_request` | 422 `FEED_REDIRECT_REFUSED` |
| Feed body over 1 MB / not UTF-8 | `service/feed_fetch.py::fetch` | 422 `IMPORT_TOO_LARGE` / `FEED_NOT_CSV` |
| Feed paused or not found | `service/feeds.py::run_now` | 409 `FEED_PAUSED` / 404 `NOT_FOUND` |
| Feed patched with stale revision | `service/feeds.py::patch` -> `repo/feeds.py::update` | 409 `REVISION_CONFLICT` |
| Feed run fails | `service/feeds.py::run_now` -> `repo/feeds.py::record_run` | `last_status` = error code, `last_rows` NULL, `last_errors` = row errors (first 200), 422 re-raised with them in `details.fields` |
| Feed content unchanged since last run | `service/costs.py::run_import` | `already_applied: true`, `last_status 'ok'`, `last_rows` = earlier batch count |
| DNS rebinding between check and connect | `service/feed_fetch.py` (module `ponytail:` note) | known window; address not pinned |
| Sale before the imported receipt date | `profit/repo/read.py::line_aggregates` | batch ignored for that sale; COGS NULL + `cogs_missing` count if no earlier batch |
| Store-specific vs workspace batch | `profit/repo/read.py::line_aggregates` (`ORDER BY (b.store_id IS NULL)`) | store batch wins; imports always write `store_id` NULL |
| Import into a closed period | none (README: no closed-period guard yet, CALC-024) | batch applies retroactively to past sales on next read |

## 6. Errors
All non-2xx use the envelope from `app/errors.py::error_response`.
| Code | Status | When |
|---|---|---|
| `VALIDATION_ERROR` | 422 | `ImportBody` / `FeedBody` / `FeedPatch` schema failure (FastAPI handler) |
| `IMPORT_TOO_LARGE` | 422 | content > 1 MB, > 5,000 rows, or feed body > 1 MB |
| `IMPORT_COLUMNS` | 422 | header lacks `receipt_date`, `unit_cost`, `currency`, or all of `sku` / `ean` / `upc` |
| `IMPORT_HAS_ERRORS` | 422 | commit with any row error |
| `FEED_URL_INVALID` | 422 | non-https, userinfo, non-standard port |
| `FEED_URL_BLOCKED` | 422 | resolved address not global |
| `FEED_UNREACHABLE` | 422 | DNS failure or download failure |
| `FEED_REDIRECT_REFUSED` | 422 | feed answered with a redirect |
| `FEED_NOT_CSV` | 422 | feed body not UTF-8 |
| `FEED_PAUSED` | 409 | run on an inactive feed |
| `REVISION_CONFLICT` | 409 | feed patch with stale revision or deleted feed |
| `NOT_FOUND` | 404 | feed missing, workspace not a member, permission missing (out of scope) |
| `DEMO_READ_ONLY` | 403 | any write in a demo workspace |
| `CSRF_REJECTED` | 403 | write without a valid CSRF token / origin |
| `INTERNAL_ERROR` | 500 | concurrent duplicate commit (unique violation), any unexpected exception |

Row-level codes returned in the 200 `errors[]` list (not HTTP statuses): `FORMULA_REJECTED`,
`UNMATCHED_IDENTIFIER`, `AMBIGUOUS_MATCH`, `INVALID_DATE`, `INVALID_AMOUNT`, `INVALID_CURRENCY`.

## 7. Tests that cover it
| Test | Covers |
|---|---|
| `api/tests/costing/test_cogs_completion.py::test_cost_import_validate_commit_and_export` (REQ-026) | export header with BOM; validate_only returns `UNMATCHED_IDENTIFIER`, `INVALID_DATE`, `INVALID_AMOUNT`, `FORMULA_REJECTED`; commit with errors -> 422 `IMPORT_HAS_ERRORS`; clean commit adds 1 batch; second commit `already_applied`; history lists the file |
| `api/tests/costing/test_cogs_completion.py::test_feed_url_guard_and_run` (REQ-027) | `FEED_URL_INVALID` (http), `FEED_URL_BLOCKED` (10.0.0.5); add feed; run applies 1 batch; failing fetch -> 422 `FEED_UNREACHABLE` with `last_status` stored and `last_rows` NULL; paused feed run -> 409 |
| `api/tests/costing/test_cogs_completion.py::test_feed_fetch_guards_without_network` (REQ-027) | userinfo and port 8443 refused; DNS failure -> `FEED_UNREACHABLE`; public address passes; body > 1 MB -> `IMPORT_TOO_LARGE`; non-UTF-8 -> `FEED_NOT_CSV`; provider exception text never echoed; redirect -> `FEED_REDIRECT_REFUSED` |
| `api/tests/costing/test_cogs_completion.py::test_bundles_derive_costs_and_follow_components` | `recompute_bundle` after a component batch changes (the path `run_import` reuses) |
| `api/tests/golden/test_vectors.py` (GV-127) | CALC-087 via `domain/rules.py::match_master` (also what the import calls) |
| `web/src/pages/costs/CostImport/CostImport.Tests.tsx` › "REQ-026 / REQ-027 cost import and feeds (SCR-023 / SCR-025)" › "applies only after a clean validation of the same content" | Apply disabled after a validation with problems, enabled after a clean one; add-feed POST; axe clean |

Gaps closed 2026-12-17 (`api/tests/costing/test_cost_import_gaps.py`):
- `AMBIGUOUS_MATCH`, `INVALID_CURRENCY`, `IMPORT_COLUMNS`.
- The 5,000-row and 1 MB limits. Content over 1,000,000 characters is refused earlier, by the
  request schema (400).
- The 200-error cap, with `rows` still counting every row.
- Matching by channel SKU and by Shopify variant gid.
- `validate_only` writes no batch and no audit row; commit writes one `cost_import.committed` row.
- An imported batch reaching profit COGS from its `receipt_date`.
- A bundle refresh triggered by an import.
- Covered earlier with the 2026-12-16 fixes (`test_cogs_completion.py`):
  - same-date duplicates (`DUPLICATE_ROW`, `BATCH_EXISTS`, `unchanged`);
  - concurrent commits of one file (`already_applied`).
- The import and feed codes are now in `app/errors.py::ERROR_CODES`.

Code gaps closed 2026-12-17 (WP-09; tests in `test_cost_import_gaps.py`, `CostImport.Tests.tsx`):
- The import decides each row with `domain/rules.py::match_master` (CALC-087); `_variants` only
  indexes candidates by value. The `sku` cell is compared with SKUs and Shopify variant gids.
- Optional `ean` / `upc` columns match `cost.sku_map.ean` / `upc` (§3.6); a file needs `sku`, `ean`
  or `upc`. EAN / UPC disagreeing with the SKU, or shared by two products -> `AMBIGUOUS_MATCH`.
  Nothing fills those columns yet: the Shopify query does not read `barcode` (a later slice must
  add it to `integration/connector_contracts.md` and the cassette first). Export is unchanged.
- A failed feed run stores its row errors (first 200; row, field, code, message) in
  `cost.cogs_feed.last_errors` (migration `0027_cogs_feed_errors`); `GET /cogs-feeds` returns them,
  `POST /run` and an upload commit with errors return them under `error.details.fields`.

Code gaps still open (behaviour, not tests):
- There is no closed-period guard (CALC-024).
