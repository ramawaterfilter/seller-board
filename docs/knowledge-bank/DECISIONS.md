# Decisions

## 2026-10-12 — start local implementation

The user requested project inspection, implementation and a persistent knowledge
bank. This authorizes ordinary local development. The existing cloud/GitHub
handoff remains the later delivery plan. No repository was initialized or pushed;
there was no .git directory at intake.

Use the supplied stack and current register. Preserve all requirements as
UNACCEPTED and the WP-01 freeze as DRAFT. Draft source inventories and discovery
documents do not prove live API facts or close human discovery questions.

Start WP-03 with API startup/settings/errors/health, an independent local slice.
Do not claim the full foundation or WP-01 is complete. Auth, RBAC and durable
storage come next; provider access and CA approvals remain human dependencies.

Initial readiness returned 503 pending adapters. The persistence slice now probes
the database migration and Redis and returns 503 unless both respond. This is
dependency health only, not evidence that business features or authentication exist.

Keep supplied engineering scripts unchanged. Use PYTHONUTF8=1 and
PYTHONIOENCODING=utf-8 for their Windows runs; wrappers set both explicitly.

Root AGENTS.md and prompts/AGENTS.md remain identical; both include the continuity
protocol so later bootstrap copies preserve it. Knowledge notes are navigation,
not a replacement for task-specific code and specification review.

## 2026-10-12 — WP-03 persistence slice

Use SQLAlchemy with asyncpg for runtime and psycopg for sync migrations. This avoids
psycopg's Windows async loop constraints. Runtime connections always assume the
restricted app_rw role; migration connections retain schema-owner permissions.
Dev/stage require explicit PostgreSQL/Redis URLs; missing local/test URLs produce
unavailable readiness. Connection values are hidden in Settings representations.

Create ws.workspace from the supplied DDL now to satisfy role/scope/job foreign
keys. Leave legal entities, stores, markets and periods for WP-04. Auth routes,
worker dispatch and privacy processing are separate remaining slices of WP-03.

Downgrade of the first migration preserves tables/data/security and only removes
the Alembic revision; re-upgrade is idempotent. This is the chosen interpretation
of the supplied additive-only / no-DROP rule, documented for human review. It does
not claim destructive rollback or reverse application writes. Audit starts with a
default partition; scheduled monthly partition maintenance is pending worker work.

## 2026-10-12 — user requested frontend implementation

Build a local React/Vite slice now in response to the user's explicit frontend
request, before the remaining foundation tasks. Preserve scope and DRAFT acceptance.
Use existing authentication APIs without changing cookie/origin protections.
Vite port 5173 proxies /api to port 8000; no broad CORS and no hosted deployment.
Use React 18, strict TypeScript, Lucide and token styles; native labelled controls
and a native modal dialog avoid extra component/router dependencies for this slice.
Full shadcn/Tailwind system rollout remains later WP-02 work.

Offer an explicitly disconnected interface preview for viewing before enrollment.
It does not create a session or bypass API authorization. Missing source/financial
data remains missing, and unbuilt modules are disabled. Do not fabricate workspace
names: the existing /me endpoint supplies IDs only. Settings lists real permission
grants; profit visibility requires profit.read, with server checks authoritative.
Node 22 stays the target; allow installed Node 24 for local development (build passed).

Live database verification remains blocked by unavailable Docker daemon/service
access. Keep the real PostgreSQL tests explicitly skipped until the engine is ready;
do not claim database security or migration round trip has passed from offline SQL.

## 2026-10-12 — authentication slice

Direct localhost service access became available. Implement local/test authentication
now; AWS/Vault key adapters and a real email sender are later work, not fake successes.
Use argon2-cffi defaults (Argon2id), RFC 6238 TOTP with drift/replay tracking, Fernet
for enrolled secrets, and keyed email digests bound to single-use challenges.
The local helper prompts a human for a synthetic password; keys/enrollment artifacts
stay in .tmp. No secret key, user password or OTP is returned by login APIs or logged.

Always require MFA in this slice. Remember-device and reset/enrollment UI remain
pending. Sessions use opaque random tokens and DB hashes, with 12-hour idle/seven-day
absolute limits. Only MFA success resets account failures. Re-login rotates the
session, logout revokes it, and unsafe requests need CSRF plus allowed Origin.

The rate limiter uses direct peer addresses; forwarded headers are untrusted until
a proxy configuration is reviewed. Throttling fails closed if Redis is unavailable.
Counter/audit updates commit on authentication rejection rather than rolling back.

Global authentication audits cannot be SELECTed by runtime. Fix the shared append
helper to allocate an ID before INSERT instead of broadening its SELECT policy for
RETURNING. Membership lookup uses a transaction-local authenticated actor scope
policy; business workspace context is selected only after checking membership.

Coverage must declare thread and greenlet concurrency for SQLAlchemy async execution;
without greenlet tracing it incorrectly missed executed authentication paths.

## 2026-10-12 — temporary local password-only login

User explicitly requested removing the authenticator step for now. Add opt-in
RCI_LOCAL_PASSWORD_LOGIN (default false), allowed only in local, and enable in
the current git-ignored .env. Retain enrolled secrets/MFA paths for restoring it.
Do not impersonate MFA verification: password-only sessions have null
mfa_verified_at and require the local flag to authenticate. Audit records use
password_local. Existing cookie, CSRF, throttling, expiry and authorization apply.
Frontend accepts either authenticated login or an MFA challenge; Settings reflects
the actual session authentication method. This is a local exception, not acceptance
of the draft MFA requirement or a change to dev/stage policy.

## 2026-10-12 — multi-store Shopify local slice

User requested Shopify connection and clarified five different stores. Build a
local manual integration slice now while keeping full WP-05/12 acceptance pending.
Multiple ing.connector rows per workspace; never a global token/assumed store.
Use verified 2026-07 read queries and reject write scopes. Human terminal enrolls
encrypted credentials, bound to workspace/store; no secrets in frontend/config.
Support own-organization client credentials and a manually provisioned offline
token; other-merchant OAuth installer/refresh and cloud key adapters remain pending.
Store ownership/domains/approval outcomes unknown; fail closed instead of guessing.

Create a separate local integration workspace for the synthetic user, preserving
the demo write guard. Use existing connectors.manage with full product and matching
country/wildcard grants. Country/currency/timezone verified via Shopify probe.
Deferred nullable store_id integration until WP-04 directory/legal entities exist.

Manual jobs persist status in Postgres but execute in the API process with deadlines;
move to arq/bulk before unattended or large-store use. No claimed automatic sync,
webhooks/Payments or profit. Append sanitized records with partition-independent
idempotency receipts; retain partial imports explicitly on failure. Snapshot
inventory versions use job IDs to retain reversions; order lines use parent time.

## 2026-12-14 — replica of the RAMA product workbench mockup

The Owner asked for a complete working replica of the RAMA Commerce Intelligence
product workbench mockup (vanilla-JS prototype with synthetic data), Shopify first
for India / UK / US / EU stores, all screen groups. Decisions taken with the user:
UI first on a server-side synthetic demo dataset, then real Shopify data on the same
screens; one store per entity (INR / GBP / USD / EUR) plus a Consolidated view using
a manually entered, dated FX table (no live FX). Calculations are written once in
the server profit engine (Decimal, golden vectors as oracle); the demo workspace is
seeded with synthetic ledger facts, so phase 2 only adds Shopify normalization.
The mockup is a behavioural/visual reference, never a formula source. Its
vendor-named compat label stays "Compat mode"; its ChatGPT sign-in and browser
storage are not replicated. Screens without register IDs (manual marketplace
uploads, shared storage, product-review workbench) wait for CC-001. Milestones
M0..M10 and HLD/LLD are in REPLICA_PLAN.md.

## 2026-12-14 — replica M1 shell: mockup information architecture

Sidebar follows the mockup's groups (Shopify & B2B, Profit & operations, Channels,
Reports & settings) with module tags M01..M13 derived from the register domain, as
approved in REPLICA_PLAN.md; this replaces the earlier Profit / Inventory / Money Back /
Alerts / Channels / B2B / Settings grouping of the parity profile (Owner decision for
the replica). Every screen still comes only from ROUTES (register); omitted screens and
CC-001 items have no entry. Colour-coded period tiles are kept from the parity profile
until the profit screens are rebuilt in M4 (the mockup uses neutral tiles). No router
dependency: a ROUTES-derived matcher; parameterised routes without a value use 'all'
(list view), fixed paths win over parameter paths. Report filters (entity, channel,
store, period key, currency) live in the URL query; period boundaries stay server-side.

## 2026-12-14 — replica M4: INR grouping and P&L mode identity precision

- INR amounts render with Indian lakh/crore grouping (₹12,34,567.89) as in the replica
  mockup; other currencies keep 3-digit grouping. Presentation only (Money component).
- The compat == CM net-profit identity (§3.10) is checked at storage precision (4 dp),
  as the spec states. FX conversion through inverse/cross rates gives non-terminating
  Decimals whose two groupings can differ in the 28th digit; comparing unquantized
  values raised a false PL_MODE_MISMATCH (found in the M4 browser check, regression
  test added).

## 2026-12-16 — architecture: atomic web layers + Tailwind, enforced API layers

Owner approved WEB_ARCHITECTURE_PLAN.md (2026-12-16) after studying the
system-design-journey frontend/backend projects, Atomic Design (Brad Frost) and the
Atlassian "design system with AI" approach.
- Web: five atomic layers (atoms → molecules → organisms → templates → pages) with
  one-way imports, pages never import pages, one service boundary (`services/http` is
  the only fetch, `services/storage` the only localStorage), suffix naming from the
  reference repo (`X.Component.tsx`, `X.Types.ts`, `X.Tests.tsx`, pages `X.Layout.tsx`,
  `X.Services.ts`, `Parts/`). Styling moves to Tailwind v4 mapped onto the existing
  tokens (`@theme inline`, default palette reset), approved dev dependencies
  `tailwindcss` + `@tailwindcss/vite`. Not adopted: Redux/redux-saga, CSS Modules,
  mocks-first data.
- API: keep the spec §2 contexts (domain / service / repo / api); the code drifted
  (SQL in routers, repo layer mostly unused). SQL belongs in `repo/`, routers stay thin,
  cross-context access only through services, shared HTTP deps move to `platform/`.
- Enforcement: the `import-linter` contracts named in AGENTS.md were never configured.
  Until that dependency is approved, a pytest AST guard (`api/tests/architecture/`) and a
  Vitest guard (`web/src/test/guards/`) enforce the layer rules, each with an allow-list
  of today's violations that may only shrink (a fixed file must leave the list).
- Migration is phased (web 0–6, API B0–B4), behaviour-preserving, one PR per phase.

## 2026-12-17 — LLD Low findings: spec drift resolved by the owner

The owner chose the following, so the code now matches spec §7.4, §6.3, §5.3 and §7.1:

- **B2B posting follows spec §7.4.** The maker or the checker may post, but only after a
  different person approved the document.
  - Approval stays maker != checker (service, DB CHECK and trigger).
  - Posting still needs the `b2b.approve` grant.
- **If-Match is accepted alongside the body revision.** `IfMatchMiddleware` puts
  `If-Match: "rev-N"` where each route already reads `revision`.
  - A body or query revision that disagrees with the header is a 400.
  - The web keeps sending the body revision.
  - Not done: ETag headers on GET.
- **Sync retries are built with additive columns only**, with no CHECK change: a migration
  must not DROP a constraint.
  - New columns `attempt` and `next_retry_at`.
  - `retrying` is a queued job with `next_retry_at` set; `dead` is a failed job with
    `SYNC_DEAD`. The API reports both names.
  - Retries happen only in worker mode; inline runs have no worker.
  - Not done: honouring `Retry-After` from the provider (the backoff step is used instead).

## 2026-12-17 — period close: owner decisions; WP-31 build choices

The owner decided period close (REQ-174, CALC-024, GV-025) as follows; the code follows it
(migration `0032_period_close_store`):
- **Per-store periods.** Each store's months close separately (`ws.period.store_id` set; the
  store's timezone sets the month bounds and the "has ended" check). The Periods tab lists months
  per store with a store filter; close, reopen and the drift check work per store, and only a
  store's latest closed month can be reopened (422 `LATER_PERIOD_CLOSED`). A workspace-level row
  (store_id NULL) from before 0031 stays readable and counts as closed for every store; new
  closes are per store.
- Late orders, refunds and fees post live to the store's earliest open month with
  `ORIGINAL:<month>` lineage (`ws.posted_day(ws, store, day, recorded_at)`); no
  `posted_period_key` column is stored. Reopening returns them to their own month.
- **A restated order of a closed month posts the difference.** Its lines stay as closed (frozen
  from then on); new minus counted per line (units, price, tax, promo, shipping; a remapped
  variant is reversed and re-booked) is appended to `ledger.order_restatement` and read by the
  book at the store's first open month, COGS at the order's own day. The closed month and its
  close hash do not move; compat == CM still holds. Header-only changes (status, tags,
  destination, payment method) of a frozen order are not posted; refunds and fees still arrive
  as their own events.
- **Late costs unchanged:** cost batches and expenses that would change a closed month are
  refused with 422 `PERIOD_CLOSED` naming the month and store and a suggested month. An
  all-store batch or a workspace-wide expense is refused when any store's month would change.
  B2B posting checks the document's store (`b2b.invoice.store_id`).
- **Settings that would alter a closed month are refused** (422 `PERIOD_CLOSED`, month and store
  in `details`), by database triggers so every write path meets them: shipping / pick-pack and
  return profiles and payment-fee rules (by their effective dates), order inclusion rules (when a
  matched order posts in a closed month), fee taxonomy reclassification (when an event of the
  code posts in a closed month), FX rates (`ws.currency_rate`, from the rate date on) and the
  store's P&L settings (timezone, currency, tax basis, shipping policy, refund booking, refunded
  COGS policy, pending returns). Edits that only touch open months go through.
- Still detected only by `close_hash` drift (`CLOSED_PERIOD_DRIFT`): product unsellable-recovery
  %, SKU remapping of existing lines, ad spend restatements, courier matching, and a sync that
  commits just after a close.

WP-31 choices (the first four were superseded the same day by the owner decisions below):
- ~~One TDS certificate reference per receipt. Per customer x quarter needs CA input.~~
- ~~`max_disc_pct` on price lists is stored but not enforced (no approval note).~~
- ~~Inclusive price lists are not used for filling prices.~~
- ~~There is no price-list CSV import.~~
- Exports use region key `EXPORT`.
- Map regions use ISO state codes (IN-TG / IN-OD / IN-CG). If Shopify ship-to regions are ever
  requested, their codes (possibly TS / OR / CT) need mapping to these keys, or one state shows
  as two rows. Today Shopify regions are not requested (Level 2).

## 2026-12-17 — owner UI decisions on the sign-in copy and the parity profile

- **Eyebrows kept.** The small capitals labels (sign-in, workspace picker, sidebar group
  captions) stay as in the mockup: capitals from the text, 12 px, no letter-spacing. They are
  one atom, `components/atoms/Eyebrow`, the only exception to the sentence-case rule in
  `web/docs/visual-quality.md`. The data-quality caption was never capitals and stays
  "Data quality".
- **Sign-in headline is "Sign in"** (was "Welcome back"); the product name stays in the lead
  under it.
- **Period tiles keep their five colours** (parity profile). They stay colour-blind safe: each
  tile is named by its period text and forecast is also dashed.
- Login and the workspace picker were already in `pages/auth/<Screen>/` with the atomic
  layers; the structure guard's allow-list was already empty, so it did not change.

WP-31 owner decisions (2026-12-17), built in migration 0031 `b2b_discount_tds` (additive):
- Discount above the list maximum needs a reason. When a line discount is above its price-list
  tier's `max_disc_pct` (filled or typed list price alike), the draft is accepted only with one
  typed reason per document (`discount_reason`, 3-300 characters); otherwise 422
  `DISCOUNT_REASON_REQUIRED` with `details.lines`. The reason is stored on `b2b.invoice`, written
  to the draft's audit row and shown to the checker on SCR-124 (list flag + detail notice). No
  excess -> no reason kept; editing a draft re-checks. Maker != checker is unchanged. The invoice
  CSV import has no reason column, so an imported line above the maximum fails at commit with
  that code.
- Price-list import (REQ-106): `POST /b2b/price-lists/import` for one selling entity, CSV only
  (the B2B import is CSV only). Columns `list_code, list_name, sku, min_qty, price, currency,
  valid_from`, optional `valid_to, max_disc_pct` (a fraction, like the API) and `tax_inclusive`
  (true is refused). The owner's "list name" is split into a code (identifies the list) and a
  name (needed only to create a new list; an existing list keeps its name). New lists start at
  their earliest row and stay open-ended; rows for existing lists must start inside the list's
  dates and use its currency. Commit replaces the live tier with the same list + SKU + min qty +
  valid_from (soft-deleted, never removed), bumps the list revision, writes one audit row and is
  idempotent per entity x file SHA-256 (`b2b.price_list_import`). Limits as the cost import: 1 MB,
  5,000 rows, 200 errors returned. The entry is on SCR-126 ("What to import: Price lists").
- TDS certificates per customer x quarter (F-M05): one certificate (number, date, amount in INR)
  per customer x Indian FY quarter (Apr-Jun = Q1) in `b2b.tds_quarter_certificate`, recorded once
  (409 `TDS_CERTIFICATE_SET_ONCE`; no correction path yet). It clears EXPECTED TDS on that
  customer's live receipts dated in the quarter. Per quarter: TDS withheld (INR at the receipt
  rate), certificate amount, difference (certificate - withheld) and status EXPECTED / RECEIVED /
  MISMATCH; receipts in a MISMATCH quarter read MISMATCH. `POST /b2b/tds-certificates` replaces
  the per-receipt endpoint. The 0030 per-receipt `b2b.tds_certificate` rows stay readable: such a
  receipt still reads RECEIVED, and a quarter whose receipts all have one reads RECEIVED (their
  meaning was not migrated: they carry no amount). Rates and thresholds stay settings
  (UNVERIFIED until CA sign-off).
- Prices stay ex-GST: `tax_inclusive=true` is refused with 400 `VALIDATION_ERROR`
  (`details.fields.tax_inclusive`) on create / update and as row error `TAX_INCLUSIVE_REJECTED`
  on import.

## 2026-12-17 — WP-37 manual ad spend (owner request)

The owner typed monthly ad spend as an indirect expense, so it counted in net profit but not
as Advertising, and ROAS / POAS / MER / TACOS showed "—". Manual ad spend now feeds the
Advertising line (REQ-117, F-D19; CALC-079 / 030 / 031 / 059). Spend only (marketing omitted
v0.3): no campaigns, no platform calls, no write scopes.
- New `app/advertising` context (schema `ads`). Manual accounts are `ads.ad_account` rows with
  `manual = true`, a `name` (unique per workspace, case-insensitive; CSV rows name it) and the
  one `store_id` they feed (migration `0033_manual_ad_spend`, additive). Legal entity and
  timezone come from the store, currency defaults to the store's; `external_account_id` is a
  generated `MANUAL-…` key; `spend_source = 'connector'`. Accounts can be paused / resumed
  (paused: no new spend, existing spend stays).
- Behind them is one `ing.connector` per workspace (deterministic id; `CON-05` / `read` /
  `disconnected` are the only values the 0003 CHECKs allow, as in the demo seeder; config
  `{"manual_ad_spend": true}`, no store, no credential). It is hidden from the connections list
  and, having no store, never counts towards store freshness.
- Every manual day is written as `ads.ad_spend_day` `source = 'csv_upload'` (ESTIMATE, flag
  `AD_SPEND_ESTIMATE`, "est.") through the raw-first ledger writer (raw payload + revision,
  cause `manual_edit`, later writes `restatement`). An `api` row of the same account x day is
  never overwritten (rule 15); such days are reported as `superseded_days`.
- Monthly total: spread evenly over the calendar days of the month with `calcs.allocate`
  (equal weights, quantum 0.0001), so the days sum back exactly. Days whose manual value is
  unchanged are skipped, so re-entering the same figure writes nothing and a new figure
  replaces the month. Because a re-entry can repeat earlier content (A -> B -> A), these writes
  pass a per-request nonce into the raw idempotency key (`writer.ingest(nonce=...)`; empty
  nonce = old behaviour).
- Delete month: the month's `csv_upload` days are restated to 0 through the writer (no DELETE
  grant on `ads.*`; replay from raw reproduces the deletion). A day restated to 0 no longer
  raises `AD_SPEND_ESTIMATE` (profit `spend_aggregates`), and the month disappears from the list.
- Daily CSV (`date, account, amount, currency`): validate_only -> commit with the cost-import
  limits (1 MB, 5,000 rows, first 200 errors, formula cells refused). Row errors:
  `UNKNOWN_ACCOUNT`, `AD_ACCOUNT_PAUSED`, `CURRENCY_MISMATCH` (must equal the account's),
  `INVALID_AMOUNT`, `INVALID_DATE`, `PERIOD_CLOSED`, `DUPLICATE_ROW`. Idempotency is per day
  (unchanged days are skipped) rather than per file hash, so an identical file writes nothing.
- A month in a closed period of the account's store: 422 `PERIOD_CLOSED` with the suggested
  month. New envelope codes `AD_ACCOUNT_EXISTS` (409) and `AD_ACCOUNT_PAUSED` (422). Grants:
  `costing.read` / `costing.write`, like Expenses. Every write is audited.
- Web: no register screen id fits, and `routes.ts` is generated, so "Manual ad spend" is a
  `?tab=ad-spend` tab of SCR-030 (Indirect expenses), the pattern SCR-064 uses; `nav.ts` holds
  register screens only, so it has no entry of its own.
- Open: linking a manual account to a later real API account (CON-02/08/09) is not built; until
  it is, an API connector for the same platform account creates a different `ad_account`, and
  the owner must delete the manual months to avoid counting both.

## 2026-12-17 — WP-09 merge a duplicate product into the real product (owner request)

The owner's Shopify store has duplicate products used for different purposes (a SKU-less
"…-Subscription plan" variant keyed by its Shopify variant gid is the same physical item as the
SKU'd product). The duplicates sell at 0 inside filter orders and have no cost, so COGS was
missing and net profit blank. Owner decisions (2026-12-17): merge, not remove — the duplicate's
sales stay counted but are reported under the target and use the target's COGS (CALC-087 one
COGS master shared across identifiers; REQ-024, REQ-085); all open months change, closed months
stay frozen (REQ-174); merging removes no line, so no order disappears.
- Read-time mapping, ledger rows never rewritten: `cost.variant_merge` (workspace_id,
  from_variant_id unique among live rows, to_variant_id, effective_from, created_by, revision,
  deleted_at; RLS like other cost tables) and one SQL function `cost.effective_variant(ws,
  variant, day)` (migration `0034_variant_merge`, additive). Every profit read that groups or
  costs by an order / refund / restatement line variant goes through it on the line's
  store-local order day (`profit/repo/read.py` `ORDER_VARIANT` / `RESTATED_VARIANT` /
  `REFUND_VARIANT`): line aggregates and their COGS lookup, refund aggregates (COGS restored and
  recovery %), order cost lines (fulfilment profiles per variant), order headers (products on an
  order), the refunds report and the B2B read (document day). A refund follows its sale (order
  day), so it restores the cost its sale used. Lineage counts rows only and needed no change.
- `effective_from` is set by the service: the first day after the latest closed month of the
  stores the duplicate sold in (order lines or restatements; workspace-level closes count for
  every store), or 1970-01-01 when none is closed. Lines before it keep their own variant, so a
  closed month's summary and close_hash do not move; facts recorded later post to open months
  (ws.posted_day) and so never reach a closed month either.
- No chains: a variant cannot merge into itself, a merged variant cannot be a target, a target
  cannot be merged; both variants must be in the workspace (404 otherwise). Writes take a
  per-workspace advisory lock. New envelope code `MERGE_INVALID` (422).
- Unmerge soft-deletes the row (revision / If-Match; 409 when stale) and is refused with 422
  `PERIOD_CLOSED` (the month) once a month on or after effective_from has been closed for a store
  the duplicate sold in. A re-merge is a new row. Audit `product.merged` / `product.unmerged`.
  Grants `costing.write` (change) / `costing.read` (list); demo is read-only.
- `GET /products` gains `merged_into` (target variant id, sku, title, effective_from, revision)
  and `merged_from` (count); a target's units count its merged duplicates' open-month lines.
- Data quality: a merged duplicate is not reported as missing COGS (its closed-month lines keep
  their own, missing, cost). Inventory velocity sums the duplicate's units into the target
  (same function); customers / replenishment read the book and follow automatically.
- Web SCR-020: "Merge into…" per row (picker by SKU / title; unmerged targets only), "Merged
  into <SKU>" badge with "Undo merge", merged duplicates hidden behind "Show merged products
  (n)", and the note "Sales of a merged product count under its target and use the target's
  cost; closed months are not changed."

## 2026-12-28 — B2B for VAT_SELLER entities (CC-002, owner request)

The owner keeps UK dealer invoices (GB entity, GBP) in a sheet and asked to bring them into
RCI. The B2B module is Indian-GST only (INR, GST state, HSN rates, CGST/SGST/IGST). Decision:
a tax regime per legal entity (`tax.entity_setting.tax_regime`, canonical CALC-113 enum), VAT as
its own tax bucket (`vat` columns, `supply_type = 'vat'`), an effective-dated `tax.vat_rate`
master, profit and receivables reading B2B facts in the document currency, and a dealer-sheet
adapter for the import screen. Rejected: booking VAT into IGST (misreports a legal document);
treating UK sales as Indian export invoices (wrong entity and tax). Tax treatment (ex-VAT prices,
standard rate, April–March FY label, freight at the principal rate) is UNVERIFIED until the
accountant confirms. Design: `docs/superpowers/specs/2026-12-28-b2b-vat-seller-design.md`;
change control `docs/governance/CC-002_b2b_vat_seller.md`.
