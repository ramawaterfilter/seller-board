# Flow LLDs (API B4, 2026-12-16)

One low-level design per critical flow, written from the code at `9eb3efa` with the template
`docs/architecture/lld-template.md`. Every `path::function` reference was checked to resolve to a
real definition (113 / 113); every register ID was checked against `engineering/scope_register.json`
and `engineering/golden_vectors.json` (the register checker scans only top-level `docs/*.md`).
Refresh a document when its flow changes, and update its "Last verified against code" line.

| Flow | Document |
|---|---|
| Shopify sync job (queue, worker, raw store, normalize) | [shopify-sync-job.md](shopify-sync-job.md) |
| Product cost import and recurring feeds | [cost-import.md](cost-import.md) |
| Profit book build (scope, cells, FX, P&L lines, lineage) | [profit-book-build.md](profit-book-build.md) |
| B2B document post (maker / checker, numbering, GST, immutability) | [b2b-post.md](b2b-post.md) |

## Findings while writing them

Fixed 2026-12-16:

- **High, fixed:** CSV cost import now checks same SKU + same date.
  - A repeat inside the file is rejected as `DUPLICATE_ROW`.
  - An existing batch with the same cost is skipped and counted as `unchanged`.
  - An existing batch with a different cost is rejected as `BATCH_EXISTS`.
  - Every latest-batch lookup now breaks ties by `created_at DESC, id DESC`.
  - Code: `costing/service/costs.py::run_import`, `costing/repo/imports.py::batches_on`.
- **High, fixed:** on FX_MISSING, money ratios are now null instead of being computed from
  placeholder-zero sums.
  - Covers `metrics_out`, the lineage `drawer` and tile `sales_vs_prior`.
  - Unit ratios such as `pct_refunds` are kept.
  - Code: `profit/service/views.py::fx_ratio`, `sales_change`.
- Medium, all five fixed:
  - Expense allocation now flags a workspace-wide expense share FX_MISSING (money null) on a
    day when a store's sales cannot be converted. Code: `profit/service/book.py::add_expenses`.
  - Lineage `sources` applies the free-item predicate, so free-item removals are no longer
    counted as refunds. Code: `profit/repo/lineage.py`.
  - Job finish only updates a queued or running job; a job already swept as
    SYNC_INTERRUPTED keeps that outcome.
  - A "Sync now" that races the scheduler gets 409 `SHOPIFY_SYNC_ACTIVE` instead of 500
    (`ON CONFLICT DO NOTHING` on the active-job index).
    Code for both sync items: `ingestion/repo/sync_jobs.py`.
  - Cancelling an already-cancelled B2B invoice returns 409 `INVALID_STATE_TRANSITION`.
    Code: `b2b/service/workflow.py::cancel`.
  - Cost import commits are serialised per workspace with a transaction advisory lock. A
    concurrent commit of the same file waits and answers `already_applied`.
    Code: `costing/repo/imports.py::lock_commits`.
- Low, both fixed 2026-12-17 (owner decisions in `docs/knowledge-bank/DECISIONS.md`):
  - B2B post follows spec §7.4: the maker or the checker may post, but only after a different
    person approved. Approval stays maker != checker.
  - Every revisioned write also accepts `If-Match: "rev-N"`; the body / query `revision` keeps
    working, and the two must agree. Code: `platform/http/if_match.py`.
  - Sync retries (spec §5.3 / §7.1), built additively:
    - New columns `attempt` and `next_retry_at`.
    - Backoff 30 s -> 24 h over 8 attempts; throttling does not use an attempt.
    - Retrying jobs are reported as `retrying`; dead jobs (failed with `SYNC_DEAD`) as `dead`.
    - Alert `SYNC_DEAD` (RB-02); Sync now supersedes a waiting retry.
    - Code: `ingestion/domain/sync_retry.py`, migration `0026_sync_retry`.
  - `VALIDATION_ERROR` is always 400, both from FastAPI request validation and from the
    services; a test guards it.
  - `app/errors.py::ERROR_CODES` lists all 137 envelope codes and feeds the OpenAPI
    `ErrorDetail.code` enum. `api/tests/platform/test_error_codes.py` fails on a raised code
    that is missing.

- Test gaps closed 2026-12-17:
  - Every "Gaps" item in the four LLDs now has a test. Each LLD's section 7 lists them.
  - The new tests found two bugs, both fixed:
    - A B2B free sample with unknown cost was reported as 0 instead of null.
    - A connection revoked mid-sync was set back to `connected`.

Still open (behaviour, not findings above): cost import uses its own matching instead of
`match_master`, has no EAN / UPC keys, does not persist feed row errors and has no closed-period
guard; Today / MTD are not pinned by a clock seam; the cassette scanner flags three doc
placeholders (see `shopify-sync-job.md` section 7).
