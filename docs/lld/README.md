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

Still open:

| Priority | Finding | Where |
|---|---|---|
| Medium | Expense allocation gives a store zero weight when its FX rate is missing (silent) | `profit/service/book.py::add_expenses` |
| Medium | Lineage `sources` counts free-item removals as refunds (the free-item predicate is not applied there) | `profit/repo/lineage.py` |
| Medium | Job finish has no state guard and can overwrite a job already swept as SYNC_INTERRUPTED; a "Sync now" vs scheduler race returns 500 instead of 409 | `ingestion/repo/sync_jobs.py`, `ingestion/service/connections.py` |
| Medium | Cancelling an already-cancelled B2B invoice can overwrite its cancel fields | `b2b/service/workflow.py` |
| Medium | Two concurrent commits of the same cost file return 500 instead of `already_applied` | `costing/service/costs.py::run_import` |
| Low | Spec drift to decide: B2B post refuses the maker and reads `revision` from the body (spec §7.4 allows maker + `If-Match`); spec §7.1 sync states `retrying` / `dead` / `SYNC_DEAD` not implemented; validation errors return 422 where `.claude/rules/errors.md` says 400 | spec vs code |
| Low | Error codes used by import, feeds, Shopify / sync and B2B are not all listed in `app/errors.py` | `api/src/app/errors.py` |
| Tests | Untested paths listed in each document's "Gaps" line (e.g. DOC_NO_DUPLICATE, SYNC_INTERRUPTED end to end, AMBIGUOUS_MATCH, timezone day boundaries) | each LLD section 7 |
