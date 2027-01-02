# Project status — read first each session

Last updated: 2026-12-28. Application development started; no work package has
passed its complete acceptance gate. Scope remains v0.3 rev 2 DRAFT / UNACCEPTED.

## Completed locally

- 2026-12-28: CC-002 B2B VAT_SELLER (UK dealer invoices) designed and planned (4 PRs: regime +
  VAT master + documents; profit/receivables in document currency; web by regime; dealer sheet
  adapter). PR 1 built on `wp-31/vat-regime-core` (migration 0040, `tax.vat_rate` master with
  maker != checker, `tax_regime` / `vat_number` on entity settings, VAT invoices and credit notes
  by regime, customer `currency` / `vat_number`; 4 REQ tests + Hypothesis invariant; b2b 44 passed).
  PR 2 built on `wp-31/vat-profit-currency` (stacked on PR 1): migration 0041
  `v_posted_sales_fact.base_currency`; profit, sales performance and receivables read B2B
  documents in the entity's base currency (INR for GST entities, store currency for VAT_SELLER),
  receipts default to the customer's currency with the rate to the base; REQ-112 / REQ-110 tests.
  PR 3 built on `wp-31/vat-web` (stacked on PR 2): Tax masters shows every entity with its regime,
  VAT number and a VAT rate master (propose / approve); invoice entry switches to tax-code lines in
  the store currency for a VAT entity; invoices, performance, customers and collections render each
  figure in its own / base currency (totals per currency); `/b2b/lookups` entities carry
  `b2b_currency`. PR 4 built on `wp-31/dealer-sheet-import` (stacked on PR 3): the owner's dealer
  sheet is accepted on `/b2b/import` for a VAT entity (`domain/dealer_sheet.py`: invoice number
  carried down, day-first dates, freight rows, `TOTAL_MISMATCH`, currency check, dealer name ->
  customer), `ImportBody` gains `legal_entity_id` / `warehouse_code` / `tax_code`, template
  `tax_code` column with blank `hsn`; import page controls; runbook
  `docs/runbooks/b2b-dealer-sheet.md`. b2b + architecture + error codes 76 passed; web b2b 26
  passed. Tax treatment UNVERIFIED until accountant sign-off. On GitHub only PR 36
  (`wp-31/vat-profit-currency`, carrying PR 1 + PR 2) is open; PR 3 and PR 4 branches are pushed
  but have no PR yet (open in order, or set each base to the previous branch).
- 2026-12-26: SCR-138 accepts the Amazon monthly transaction report for orders, refunds, fees
  (incl. store-level advertising / FBA fees) and settlements; same file uploaded once per type.
  Order lines posted on different days take the order's earliest posted day (fix 2026-12-26).
  Refund / fee rows of earlier months' orders are skipped with a warning (fix 2026-12-26).
- 2026-12-25: SCR-138 accepts the native Amazon All Orders report for orders (shipped lines,
  `account` filter for multi-account exports); the owner's UK Amazon stores (PWF, RPW) need to be
  created in Account settings (channel amazon, market GB, GBP, Europe/London) before uploading.
- 2026-12-22: SCR-138 marketplace uploads (manual Amazon / Walmart CSV: orders, refunds, fees,
  settlements) at `/channels/uploads`, API `/api/v1/marketplace-uploads`, migration 0038; CC-001
  item 1 adopted by the Owner. Calculation audit of every implemented CALC recorded in
  `docs/qa/calc_audit_2026-12-22.md` (2 P0, 11 P1, 22 P2 open; owning WPs named per row).
- Inspected the handoff, stack, register, execution order and project rules.
- Copied root and nested agent instructions; added a knowledge bank continuity rule.
- Drafted WP-01 source inventory, owner/question register, R0 acceptance baseline
  and architecture record. Human review and freeze remain pending.
- Started WP-03: FastAPI app, validated settings, trace IDs, sanitized error
  responses, live dependency readiness, locked Python toolchain.
- Added initial PostgreSQL migration: workspace, users, roles/scopes, sessions,
  MFA, append-only partitioned audit and durable job records. Runtime database
  connections use app_rw; workspace tables have row security.
- Added transaction-scoped SQLAlchemy access, audit append service and scoped
  authorization query, now wired into authentication and permissions routes.
- Added password login (Argon2id), required MFA (TOTP / pluggable email sender),
  encrypted TOTP secrets, expiring/single-use challenges and replay protection.
- Added hashed server sessions, 12-hour idle / seven-day absolute expiry, rotation,
  CSRF-protected logout, workspace membership and product/market/function checks.
- Added migration 0002_authentication, cooldowns/throttling, auth audit events,
  no-store responses, demo write guard and local synthetic initialization helper.
- Added local PostgreSQL 16 / Redis 7 compose configuration and run instructions.
- Added React 18 / strict TypeScript / Vite frontend with TOTP login, cookie session
  restoration, workspace selection, scoped permissions and CSRF logout.
- Added responsive dark/light dashboard shell: channel/period filters, period tiles,
  view tabs, record table empty states, data-quality/lineage drawer and disconnected
  interface preview. No financial values or source records are fabricated.
- Added local multi-store CON-05 Shopify connections: Channels page, private terminal
  credential enrollment, per-store verification, manual paginated product/variant/
  inventory/recent-order import, jobs/status, pause/disconnect and sanitized raw storage.
- Added migration 0003_shopify_connections with workspace RLS, append-only raw records
  and partition-independent idempotency receipts. Applied to local application DB.
- Created a separate non-demo integration workspace for the synthetic local account:
  84b41ae2-7ef9-46d9-9b02-57711c5f5b6d. Existing demo remains read only.
- WP-03 invitations/roles backend: migration 0004_user_invitations (ws.invitation,
  token hash, pending-unique email index, workspace RLS with app.invitation_lookup
  for the accept path); users/invitations service and routes under users.manage
  (list, create/revoke with 7-day TTL, accept, replace grants, status changes).
  Maker/checker self-grant guard and last-admin protection enforced in the service.
- WP-03 invitations/roles frontend: /settings/users page with directory table,
  function-picker invite and edit forms, one-time token reveal (no e-mail sender
  configured), revoke, activate/deactivate and pending-invitation table; Settings
  links to it when users.manage is granted.
- WP-04 first slice (F-A03/F-A04, REQ-003/004, SCR-101): migration
  0005_workspace_settings (workspace timezone + period_start_day columns with
  editable India-first defaults; ws.store directory - unique names, rule-13
  channel enum, market/currency/timezone/period per store, workspace RLS,
  archive via active, no DELETE); GET/PATCH /workspace/settings (members read,
  users.manage write, revision 409, zoneinfo timezone + ISO currency validation,
  workspace.settings_updated audit) and GET/POST/PATCH /stores (STORE_EXISTS,
  store.created/store.updated audit); /settings/account page with workspace
   defaults form and store directory (add/edit/archive/reactivate). Local
   integration administrator granted users.manage so the writable workspace can
   configure stores and settings.
- WP-04 entity directory slice (F-A03 remainder, REQ-003/REQ-004, SCR-101
  Entity & market): migration 0006_entity_directory (ws.legal_entity and
  ws.brand - unique names per workspace, RLS, archive via active, no DELETE;
  ws.store gains optional legal_entity_id/brand_id FKs; ws.workspace gains
  fiscal_year_start_month 1..12 default 1). GET/POST/PATCH /legal-entities and
  /brands under users.manage (ENTITY_EXISTS/BRAND_EXISTS, revision 409,
  legal_entity.created/updated and brand.* audit); store create/update
  validate referenced ids under workspace RLS (404 when absent). /settings/account
  now shows Workspace defaults (incl. fiscal year start month), Legal entities,
  Brands and Store directory panels; store form gains Legal entity and Brand
  selects and the table shows both columns.
- WP-02 first slice (design system, atlas, accessibility baseline; cross-cutting,
  no F-/REQ- IDs): web test toolchain (vitest + @testing-library/* + axe-core +
  jsdom, `npm test`); web/src/routes.ts generated from the register - 70 in-scope
  routes typed as Record<ScreenId, RouteEntry>, 10 OMITTED screens deliberately
  absent (P0); docs/ux/screen_atlas.md with all 80 rows (scope, roles, owning WP,
  release); design tokens extended (typography/spacing/focus/success/info/chart
  palettes, --border-strong for control borders) with parity-dark default,
  parity-light and themes/rama.css token-only brand stub; ASSETS.md (assets +
  licences, WCAG contrast table - all 15 pairs pass); components/ui/ directory
  (Money with decimal.js HALF_EVEN, Button/Input/Select/Table/Tile/Dialog/
  StatusBadge/StaleBadge/EmptyState/ErrorState/When + IA shells Sidebar,
  ViewTabs, PeriodTiles, MorePopover, ColumnPicker, GroupBy, Heatmap,
  ChannelChips, EntitySwitch, DataQualityBarSlot); pages/Stub.tsx explicit
  unavailable state; six test suites (routes, tokens, Money, StatusBadge, axe
  a11y in both themes, no-vendor-assets IP scan).

- Replica plan M0 (2026-12-14): user wants a complete working replica of the
  RAMA product workbench mockup, Shopify first for IN/UK/US/EU, all screen groups.
  Plan with stack/HLD/LLD and milestones M0..M10 in REPLICA_PLAN.md; mockup reference
  capture in docs/ux/mockup/ (65 screens, desktop + mobile screenshots, staff e-mails
  masked); gap matrix docs/ux/mockup_gap_matrix.md; draft CC-001 (BLOCKER) for the
  three mockup areas without register IDs in docs/governance/.

- Delivery tooling (2026-12-14): pre-commit hooks (installed), GitHub Actions CI
  (api + web jobs), branch ruleset JSON (not yet applied: gh not logged in), 54 Shopify
  connector unit tests; backend 125 tests, coverage 85.94 %. See
  docs/runbooks/ci-and-branch-rules.md.

- Replica M1 shell (2026-12-14): mockup IA, ROUTES-driven routing for all 70 screens,
  URL report filters, screen-contract drawer (dev builds; Ctrl-K search removed 2026-12-21), generated screen contracts; web
  tests 38 passed. Next: M2 ledger core + synthetic demo dataset (migration 0007).

- Replica M2 ledger core (2026-12-14): migration 0007 (ledger, costing, FX, ad spend),
  raw-first idempotent writer, deterministic 4-store synthetic demo seeder; backend 151
  tests, coverage 88.56 %. Seed locally: uv run python scripts/seed_demo_ledger.py.

- Replica M3 profit engine (2026-12-14): profit domain calcs + compat/CM stacks, FX
  consolidation with lineage, /api/v1/profit/summary|tiles|pnl|products; golden-vector
  harness (38 pass, 101 strict xfail by WP); backend 216 passed, coverage 90.42 %.

- Replica M4 profit screens (2026-12-14): Business overview (KPIs, tiles, product table),
  Profit & loss (compat/CM, heatmap), Chart, channel views on /api/v1/profit/*; verified in
  the browser against a seeded local stack. Regions/Trends/Order items/XLSX/compare deferred.

- Replica M5a costing (2026-12-14): products with COGS coverage, COGS batch editor,
  fee-code mapping (API + screens, audited, revisioned); backend 228 passed, coverage
  90.67 %; verified in the browser on a seeded non-demo stack.

- Replica M5b expenses (2026-12-14): indirect expenses and variable rules recognised,
  allocated and shown in the P&L (compat Expenses line, CM variable/indirect); backend
  252 passed, coverage 90.92 %; verified in the browser on a seeded stack.

- Replica M5c fulfilment & payment fees (2026-12-14): shipping and pick & pack profiles
  (store/product, effective-dated, per-store Sum | Highest mixed-order policy) and
  payment-fee rules feed the P&L as estimates; actual gateway fees always win; backend
  266 passed, coverage 91 %; verified in the browser on a seeded stack.

- Replica M5d order rules & returns (2026-12-14): order exclusion rules by status /
  channel / tag (sales out, costs kept unless switched off), RTO rules (sale out, costs
  and return leg kept), return cost profiles with country surcharges; backend 273 passed,
  coverage 91 %; verified in the browser on a seeded stack.

- Replica M5e courier actuals (2026-12-14, F-D16 CONDITIONAL behind RCI_COURIER_ACTUALS,
  default off): canonical CSV import of courier / 3PL charges, AWB / order-reference
  matching, actual replaces estimate per order, courier-reported RTO, unmatched cost kept,
  invoice footing hold, manual match; backend 281 passed, coverage 91 %; verified in the
  browser on a seeded stack.

- Replica M4b profit tabs (2026-12-15): Regions (tile cartogram + table, CALC-111),
  Trends (product x month, forecast, compare), Order items (per-order P&L, search, paging),
  P&L compare (previous / YoY), CSV + XLSX exports; backend 286 passed, coverage 91 %;
  verified in the browser on a seeded stack.

- Replica M6a customer economics (2026-12-15, WP-14): LTV window set and buyers, product
  value by trailing window, cohorts with IMMATURE months / CAC / payback, repeat customers
  by brand (never "subscription"), replenishment cycles and due list; backend 299 passed,
  coverage 92 %; verified in the browser on a seeded stack.

- Replica M6b inventory (2026-12-15, WP-15): warehouses with shared-stock location map,
  daily stock counts, planner (weighted velocity, cover, next order, reorder to carton /
  MOQ, stock value, funds needed, missed profit), product planning settings, suppliers,
  purchase orders (receive, close -> landed-cost COGS batches), inbound, stock history and
  reconciliation; backend 319 passed, coverage 92 %; verified in the browser.

- Replica M6c exceptions & Money Back (2026-12-15, WP-16 / WP-17): alerts engine (9 rule
  types, CALC-043 dedup, auto-clear, escalation, routing; in-app delivery, e-mail stored
  as not configured), Money Back candidates from own data (warehouse losses / damaged
  stock, refunds without return, courier weight overcharges), manual claims with credits,
  appeals and realization; backend 329 passed, coverage 92 %; verified in the browser.

- Replica M7 reports & finance (2026-12-15, WP-11 / WP-25): report catalogue (10 reports,
  CSV / XLSX / JSON / Claude-ready ZIP bundle) with 30-day run history, schedules with
  signed private links (shown once, 30 days), cashflow with manual entries and CALC-073
  forecast, balanced journal export with account mapping; verified in the browser.

- Replica M8a B2B slice 31a (2026-12-15, WP-31): tax masters (effective-dated HSN rates,
  maker != checker, entity GST settings, LUT, number series), customer master with GSTIN
  checksum and masking, invoice drafts -> approve -> post (maker != checker, quantised legal
  amounts, internal gap-free or external numbers, immutable once posted at the SQL level),
  credit notes and cancellation, duplicate checks against Shopify draft / Amazon Business
  orders, CSV import (validate, then drafts only), read-only compliance reminders; verified
  in the browser with two users.

- Replica M8b B2B slice 31b (2026-12-15, WP-31): collections (append-only receipts with
  TDS and bank charges, FIFO or explicit allocation, reversals, aging buckets, MSME flag from
  the seller's Udyam status, DSO, ECL), export invoices in foreign currency with LUT / IGST
  and FX gain at receipt, stock deduction on dispatch (policy switch), commission rules,
  contribution and price realisation, and B2B in the P&L through b2b.v_posted_sales_fact
  (intercompany eliminated in the consolidated view; a duplicate override removes the
  channel order); verified in the browser.

- Replica M9 Shopify into the ledger (2026-12-15, WP-12 / WP-35): validated order / line
  queries (taxes, discounts, shipping, refunds, transactions, tags, hashed customer id),
  incremental sync by updated_at, raw -> ledger normalisation (orders, lines, refunds,
  catalogue + SKU map, inventory snapshots via the location map), store link, per-day
  raw-vs-ledger reconciliation, HMAC webhooks with GDPR request log; verified in the browser
  with synthetic raw (no real Shopify access used).

- Replica M11a Products & COGS completion + Refunds report (2026-12-15, WP-09 / WP-07):
  landed-cost elements per batch (purchase, freight, duty in COGS or as expense, insurance,
  handling, other; estimate until all final), bundles / BOM with derived dated bundle batches,
  cost CSV import (validate_only -> commit, idempotent by file hash, formula cells refused) and
  export, recurring CSV feeds (https only, public addresses only, no redirects, 1 MB, run on
  demand), refunds report SCR-034 with COGS restoration (restocked only or every item, product
  recovery %, pending counted unsellable) and refund booking month (refund or order date);
  verified in the browser.

- Replica M11b Diagnostics, Help and Account settings tabs (2026-12-15, WP-06 / WP-08 /
  WP-04 / WP-03): SCR-114 sync jobs (error code only, retry) and CALC-013 freshness per store
  feed (orders, fees, ad spend, connector) and FX (FRESH / STALE / MISSING, never 0); SCR-116
  glossary + every in-scope calculation from the register with #CALC-xxx deep links; SCR-101
  tabs Entity & market, Tax (tax basis), Calculation logic (shipping, refund booking / COGS),
  Retention (18-120 months), Privacy (export / deletion requests as audit rows, 30-day due
  date), History (audit log); verified in the browser.

- Replica M11c parallel run (2026-12-15, WP-34, F-B16 / REQ-083 / CALC-051): SCR-114
  Parallel run tab; runs per store and period (mirror | as configured), CSV upload of the
  reference tool's day / month dashboard exports (validate, then import once by file hash;
  unknown headers reported, never guessed; positive cost columns negated), comparison with this
  app's compat P&L in store currency against editable tolerances, explanations that survive
  re-comparison, exit criteria (two closed months, months / days within, all explained) and
  second-person sign-off; verified in the browser. BLOCKER-ish: the real export headers and
  sign convention are UNVERIFIED until a sample export is supplied.

- Replica M12 trust layer (2026-12-16, WP-34 / WP-08; F-B14 REQ-081, F-A05 REQ-005): live
  SCR-130 data-quality bar on every screen (GET /data-quality: missing COGS, estimated shipping /
  payment fees, unclassified fees, unmatched courier, unmapped locations, FX missing, estimated
  ad spend, stale sources; null never 0), SCR-129 lineage drawer behind an info button on KPIs,
  tiles and P&L rows (GET /explain/{metric}: CALC contract, signed inputs, compat == CM check,
  source counts, nested to 3 levels), SCR-003 Summary dashboard (/summary: per-store + Total
  tiles, chart, P&L); calc names shown without the vendor name; verified in the browser.

- Replica M13 mix and targets (2026-12-16, WP-36 / WP-32; F-M07 REQ-112 / REQ-181, F-B15
  REQ-082): SCR-121 /unified/mix entity x channel matrix in entity and reporting currency,
  intercompany elimination row, consolidated total, shares, ledger vs period-end FX, FX rates,
  elimination entries, unmatched IC invoices, unrealised profit "unknown" until buyer purchases /
  stock exist; SCR-131 /targets (migration 0023: profit.target, profit.target_lock) with
  monthly targets, actuals, variance, status, CSV import, copy last year, version lock and an MTD
  tile target rule; golden GV-114 / 120 / 121 / 139 / 148 now pass; verified in the browser.

- Shopify background sync worker (2026-12-16, WP-12 / CON-05): RCI_SYNC_RUNNER=worker queues
  syncs in ing.sync_job and scripts/run_sync_worker.py runs them (Postgres SKIP LOCKED queue,
  migration 0024 security-definer claim / due / stale functions; no new dependency); automatic
  sync every RCI_SYNC_INTERVAL_MINUTES (360) for stores synced manually at least once;
  RCI_SYNC_TIMEOUT_SECONDS (600; 3600 recommended for a first 60-day sync); store cards show
  queued / running / next sync. First real store (UK) connected read-only with client
  credentials; its first full sync had not yet completed when this was recorded.
- WP-07 period close (2026-12-17, REQ-174 / CALC-024 / GV-025; reworked on branch
  wp-07/period-close-v2 per the owner decisions, migration 0032_period_close_store): months close
  per store (store timezone; workspace-level rows from 0029 count for every store); close_hash per
  store; reopen is the store's latest closed month only with finance.period.reopen; late orders /
  refunds / fees post to the store's earliest open month with ORIGINAL:<month> lineage
  (ws.posted_day(ws, store, day, recorded_at), live); a restated closed-month order keeps its
  frozen lines and its difference posts to the first open month (ledger.order_restatement);
  cost batches, expenses, B2B posting (document's store), profiles, payment-fee rules, inclusion
  rules, fee taxonomy, FX rates and store P&L settings that would change a closed month answer
  422 PERIOD_CLOSED (month and store in details); drift via GET /periods/{id}/drift and alert
  CLOSED_PERIOD_DRIFT. Open: ad spend, courier matching, product recovery %, SKU remapping and
  header-only changes of frozen orders are only drift-detected (DECISIONS.md 2026-12-17).
- WP-31 (2026-12-17): B2B price lists (b2b.price_list / price_list_item, customer price_list_id,
  invoice list price filled from the customer's tier; 0030_b2b_price_lists), TDS certificate per
  receipt (EXPECTED until recorded; receivables tds expected / received), B2B map regions by
  place of supply (tax.gst_region_key, v_posted_sales_fact.region_key).
- WP-15 warehouses, location mapping and stock feeds (branch claude/relaxed-wozniak-a7f11a, on top
  of wp-03/architecture-phase-1; not pushed): migration 0025_stock_feeds (location_map revision +
  nullable warehouse = "not stock"; warehouse revision + stock_source shopify|feed|auto;
  inv.stock_feed / inv.stock_feed_run; inv.claim_due_stock_feed()). API /inventory/locations,
  /warehouses, /stock-feeds (+ validate / run). Feeds read a published CSV (sku, location,
  on_hand, as_of), all-or-nothing, through app/platform/feed_fetch.py (SSRF-checked; follows up
  to 3 re-checked redirects because Google Sheets publish links redirect). Due feeds run on the
  sync worker tick as the feed's creator. A warehouse counts stock from Shopify or a feed, never
  both (Shopify normalize skips feed-owned warehouses and not-stock locations). Web: tabs
  "Warehouses & locations" and "Stock feeds" on SCR-064 (?tab=locations|feeds; no register SCR
  id fits). Feed locations are stored with the existing location_map source '3pl_file'.
  Owner step: create warehouses, map the 4 Shopify locations, add the published Sheet CSV link.
- WP-34 Missing data panel (2026-12-18): SCR-130 bar "Missing data" dialog (tabs COGS /
  Courier / Payment fees / Other) over `GET /data-quality/items`, with the existing cost and
  courier imports in place; COURIER_PARTIAL is a bar check and is no longer raised by a
  payment-fee rule alone.
- UI/UX pass (2026-12-18): shared alignment / table / channel-label fixes plus five per-area
  audits (84 files); see CHANGELOG for the list and the items left for later.
- SKU mapping (2026-12-18): unmatched channel SKUs are mapped to a product from the Missing
  data COGS tab (`POST /products/sku-map`), past orders replayed from raw.
- Shopify Payments fees (2026-12-18): actual per-order fees from order transactions
  (read_orders) replace payment-fee estimates; PayPal stays estimated (CON-07).
- Audit 2026-12-19: four parallel reviews (correctness, security, performance, web); all
  confirmed findings fixed with regression tests (see CHANGELOG).
- 2026-12-19: stock counts active Shopify listings only (shared SKUs); long lists paginate
  20 / 50 / 100.

## Verification

Latest run (2026-10-20, WP-02 design-system slice): `cd web && npm test`
(vitest, jsdom): 6 files, 25 passed, 0 failed, ~5s. `cd web && npm run build`
(tsc -b strict + Vite): passed, JS 255.6 kB raw / 79.1 kB gzip. `python
engineering/check_register.py` exit 0 (atlas cross-links ok; existing CALC-046
note only). `python engineering/reference_calcs.py` 155/155 PASS.
Backend (unchanged this slice, re-run for the report): `uv run --no-sync
pytest -q` 71 passed, one Starlette/AnyIO deprecation warning, ~24s; ruff clean;
`alembic heads` single head 0006_entity_directory. NOT RUN this slice: web
`npm run lint` (no eslint installed and eslint is not in the WP-02 authorized
dependency list), mypy (not installed), Playwright/axe browser runs (web tests/
e2e not in WP-02 scope), schemathesis. Deviations recorded in CHANGELOG:
jsdom + @types/node added beyond the pack's enumerated list (required by the
authorized tests), vitest.config.ts added (test config), route table is 70 not
the pack boilerplate 80 because the 10 OMITTED screens may not have routes (P0).

Prior run (2026-10-20, WP-04 entity directory slice): `uv run --no-sync pytest -q`:
71 passed, 0 failed/skipped, one Starlette/AnyIO deprecation warning, ~23s.
`uv run --no-sync ruff check api/src api/tests api/alembic scripts`: clean.
`cd web && npm run build` (tsc -b + Vite, strict TS): passed, JS 222.8 kB raw /
65.9 kB gzip. `uv run alembic -c api/alembic.ini heads`: single head
0006_entity_directory, applied to rci_local and rci_test_foundation;
`downgrade -1` then `upgrade head` round trip passed. `python
engineering/check_register.py` exit 0; `python engineering/reference_calcs.py`
155/155 PASS. NOT RUN this slice: web `npm run lint` (script does not exist
yet), mypy (not installed in this environment), browser/axe checks for the
Account settings page. Docker postgres/redis containers running
(rci_test_foundation used via RCI_TEST_DATABASE_URL).

Shopify slice: seven read GraphQL queries validated against 2026-07 (one deprecated
Shop.billingAddress warning). Frontend build passed. Migration upgrade applied;
single head 0003_shopify_connections at that time. Local integration workspace helper ran
successfully after fixing script import paths. No agent live provider requests or
credential enrollment. Security/sync tests, migration round trip and browser/axe
checks for this slice remain pending; older backend test counts do not cover it.

User requested temporary removal of authenticator login. Added opt-in local-only
RCI_LOCAL_PASSWORD_LOGIN and enabled it in current .env. Backend returns a session
after password verification; frontend skips the MFA screen on that response.
MFA remains the default; dev/stage reject the override. Password-only sessions
have no MFA verification timestamp and become unusable when the override is off.

Local startup follow-up: /me returned DATABASE_UNAVAILABLE (503) and /readyz
reported both services not_configured. Root .env was absent; copied .env.example
to .env without overwriting existing configuration. The running API must be
restarted to load settings; post-restart readiness remains pending. Local auth
key/enrollment artifacts are also absent; initialize before attempting login.

Scope register passes and 155/155 golden vectors pass with UTF-8 mode.
Earlier user verification: 29 tests passed. Direct localhost access is now working
for the agent. The auth slice full run passed 57 tests without skips, with 97%
backend line coverage (auth service 94%, auth API 100%), including two initialization
guard checks. One existing Starlette/AnyIO deprecation warning remains.
Ruff passes. Alembic has one head, 0002_authentication; application migration was
applied. Real PostgreSQL/Redis checks cover live API readiness, MFA concurrency,
code replay, audit, expiry, logout, scope denial, demo guard and migration round trip.
Final backend count is recorded in CHANGELOG. Frontend production compilation
(strict TypeScript + Vite) passed on Node 24.16.0; target remains Node 22.
Browser, axe, frontend tests and mypy checks are pending. Interactive user
provisioning was not exercised end to end.
On this managed workspace uv's default user cache was denied during a later run;
setting UV_CACHE_DIR to `.tmp/uv-cache` resolved it. Dependencies installed and
uv.lock exists. Commands and limitations are recorded in CHANGELOG.md.

## Next concrete task

2026-12-18 run-and-audit pass: the dashboard 500s are fixed (per-row posted-day / merge
function calls + missing planner statistics; migration 0035_report_indexes); security, logic,
performance and web audits ran in parallel and their confirmed findings are fixed (CHANGELOG).
Apply 0035 on the local DB. Performance audit items done (courier actuals windowed per book;
lookups shared by the books of one request). Not done: a raw-date pre-filter on posted-day
queries (relies on PERIOD_NOT_ENDED, which the DB does not enforce). `npm run lint` runs ESLint 9 (owner approved 2026-12-18; also a pre-commit hook).


Architecture migration (WEB_ARCHITECTURE_PLAN.md, approved 2026-12-16), branch
wp-03/architecture-phase-1 (pushed). Web phases 0-6 DONE: every screen (52 + Login + workspace
picker) in pages/<group>/<Screen>/, built only from components/{atoms,molecules,organisms,
templates}; services boundary (services/http only fetch, services/storage only storage); shell is
templates/AppShell; legacy components/ui, src/shell and design/app.css deleted; Tailwind Preflight +
design/base.css. Architecture guard allow-list EMPTY. API: B0-B3 DONE: every context has thin
routers (api/<resource>.py + api/schemas.py), services per use case, ALL SQL in <context>/repo (only
platform/audit.py and platform/database.py are permanent exceptions), a README per context, an
ingestion connector registry; the API architecture allow-list is EMPTY (same as the web guard).
B4 DONE: docs/lld/{shopify-sync-job,cost-import,profit-book-build,b2b-post}.md + findings table in
docs/lld/README.md. Both High findings FIXED 2026-12-16 (cost import one batch per product and date:
DUPLICATE_ROW / BATCH_EXISTS / unchanged; latest-batch tie-break created_at, id; FX_MISSING money
ratios null). All five Medium findings FIXED 2026-12-16 too; both Low findings FIXED 2026-12-17 (owner
decisions in DECISIONS.md). All LLD test gaps covered 2026-12-17 (two bugs found and fixed:
B2B FOC unknown cost now null; mid-sync revoke no longer reset to connected). CON-05 contract
cassette + api/tests/contract/scan_cassettes.py exist (scanner clean; pre-commit hook scan-cassettes, so CI too).
2026-12-17: cross-context writes moved behind owning services (guard rule foreign-write;
documented exceptions: demo seeders, ledger raw store -> ing, ledger -> ads.ad_spend_day);
per-route lazy loading done (largest chunk 643 kB -> 293 kB); cost import uses match_master,
EAN/UPC columns, feed row errors persisted (migration 0027_cogs_feed_errors); Today / MTD tiles
pinned via report.today_in. Still open: owner decisions on sign-in copy, eyebrows, period tile
colours; period close built (WP-07 REQ-174, 0029: ws.period, posted-day lineage, cost/expense/B2B
guards, CLOSED_PERIOD_DRIFT); B2B price lists, TDS certificates, regions by state (0030); CON-05 now
fetches Order.name (ledger.order_header.order_name, migration 0028; refunds, Order items, courier
matching) and ProductVariant.barcode (-> cost.sku_map ean / upc); the next Shopify API bump must
switch barcode -> barcodes { type value } (deprecated in newer versions; see the contract).
Products: Hide / Show hidden shipped (display filter; test orders leave totals via Order rules).
Products: Merge into... (2026-12-17, migration 0034_variant_merge): a duplicate Shopify variant counts
under its target with the target's COGS in open months (cost.effective_variant, read-time; closed
months frozen). Manual ad spend tab on Expenses (0033). Migrations to apply locally: up to 0034.
Follow-ups: cost forms now default to the store / reporting currency (never a silent INR);
refunds and Order items show the Shopify order name (#1001; '#<number>' from the gid for
orders synced before names were fetched); '*' grant on user.finance in Phoenix Water UK (05:00 UTC, 2026-12-16) confirmed as intended
by the owner on 2026-12-17.

Replica plan (REPLICA_PLAN.md) supersedes the order below for UI work: next is
M10 is change-control gated (CC-001). Real Shopify data needs a human first: install the
custom app per store, run scripts/setup_shopify_credentials.py, link each connection to its
store on Stores & data sources, then Sync. BLOCKERS: DISC-10 (app path, read_all_orders,
webhook topic names), DISC-11 (Payments payouts query paths, gateway fee actuals), DISC-29
(sales channel / draft-order fields); no background scheduler yet (sync_due is shown only). WP-31 left: price lists (F-M01), CON-33 lead
pipeline (31c, conditional), unrealised FX revaluation, TDS certificate reconciliation,
B2B region detail by state, Playwright e2e. M7 left:
SCR-117 PWA, SCR-118 explain, QBO / Tally formats (DISC-23), e-mail delivery, worker
schedules, real payouts and the settlement bridge (M9). M4..M6 are complete apart from
these gaps: subscription contracts (F-F04, app of record); WP-15 SCR-065
sourcing, F-G06 prep centre, F-G11 WFS, real stock import (M9); WP-16 Amazon FBA candidates
and fee changes (CON-01) and evidence packs; WP-17 e-mail sender, scheduled runs (worker,
M9), F-H11 FBA low-inventory fee alert; CON-32 blockers below.

Earlier plan:

User requested Shopify integration and versatility for five stores. First manual
multi-store slice is implemented; follow docs/runbooks/local-shopify.md to install
apps and configure secrets in a human terminal. Domains/ownership were not given.
Choose auth per store: same-organization client credentials or a provisioned
offline token. OAuth install UI/refresh, bulk worker, webhooks/HMAC, Payments,
normalization/refund/tax/fee reconciliation and profit reporting remain pending.
DISC-10/29 remain open; current implementation is not full WP-12 acceptance.

WP-03 invitations/roles (F-A06) are now implemented end to end (backend, tests,
frontend page). Remaining WP-03 work: e-mail sender for invitation tokens and MFA
codes, AWS/Vault secret adapters, remembered-device policy, durable worker jobs,
mypy/CI gates, browser/axe acceptance for the Users page. Known gaps documented
in CHANGELOG: invited users authenticate via e-mail OTP until self-service TOTP
enrolment exists; no e-mail delivery is configured so the accept token is shown
once in the UI; ws.user.status is account-wide (deactivate blocks sign-in everywhere);
ending access to one workspace is `DELETE /users/{id}/membership` ("Remove from
workspace" on the Users page, 2026-12-21), which drops this workspace's grants only.

WP-04 entity model now covers stores, legal entities, brands and the fiscal
year start; warehouses remain (inventory slice, WP-15+). Verify the workspace
switcher against SCR-002 (the switcher already exists at /workspaces with real
names). WP-02 first slice (tokens, atlas, primitives, shells, six test suites)
is done; its remainder is App.tsx consuming ROUTES for the 70 screens (App.tsx
was outside the WP-02 authorized paths - needs an explicit scope decision or a
follow-up slice), making the Stub screens and the B2B sidebar group reachable,
and browser/axe Playwright acceptance. Then continue R0 order: WP-05
(Amazon SP-API read-only, contract fixtures only), WP-06 (raw ledger).
The workspace timezone and period_start_day values added here are defaults the
profit core (WP-07+) must consume rather than re-derive. Read
docs/runbooks/local-frontend.md to start UI and API. Do not rebuild existing auth.

## Pending work and dependencies

- Calculation audit 2026-12-22 (`docs/qa/calc_audit_2026-12-22.md`, status table at the end):
  P0 / P1 rows fixed on branch `claude/cranky-lichterman-80aeb8` except two recorded items.
  CALC-079 "non-recoverable local GST on ads" is DEFERRED to WP-37 (needs a per-store ads GST
  recoverability setting + rate; none exists; `pnl.advertising` documents it; alternatively a
  CC-nnn via WP-30 drops the term from CALC-079 / GV-103). CALC-027 settlement bridge is NOT
  WIRED: `reporting.domain.finance.settlement_bridge` has no settlement read or
  `/finance/settlements` route yet (WP-25, F-L04; the SETTLEMENT_VARIANCE alert, RB-03, depends
  on it). P2 rows stay open under their WPs. Migration `0039_b2b_return_condition` follows `0038_marketplace_uploads` (one head).

- BLOCKERS for CON-32 courier actuals (M5e, flag RCI_COURIER_ACTUALS stays off until a
  human confirms): provider file layouts and any API (DISC-33 / DISC-39); ing.connector
  admits only CON-05, so courier rows carry no connector_id (widening that CHECK is a
  change-control item); GST on courier charges is treated as recoverable until a
  legal_entity GST-recoverability setting exists (F2); nightly courier.match retry, the
  60-day window, weight-dispute / rate-card / estimate-drift checks and AWB capture from
  Shopify fulfillments (M9) are not built; scan_cassettes.py (AGENTS.md) does not exist yet.

- WP-02 remainder: App.tsx consuming ROUTES (70 stub routes reachable, B2B
  sidebar group visible) - App.tsx sits outside the WP-02 authorized paths and
  needs an explicit scope call; Playwright/axe browser acceptance; eslint/mypy
  gates (neither installed; eslint not in the authorized dependency list).
  Tokens, atlas, primitives, IA shells and the six unit/a11y/IP test suites
  are implemented and green.
- WP-01 human discovery/requirement freeze and connector access decisions.
- WP-03 remainder: real e-mail sender (invitation tokens and MFA codes),
  AWS/Vault auth key adapters, remembered-device policy, worker/scheduler/queue
  dispatch and durable job processing, broader demo fixtures, telemetry/privacy
  jobs, mypy/CI gates, browser/axe acceptance for the Users page. Invitations,
  grant editing and status changes are implemented (backend + UI).
- WP-04 remainder: warehouses (F-A03 inventory slice),
  per-store timezone/period consumption
  in the profit core (WP-07+), SCR-002 switcher verification, browser/axe
  acceptance for /settings/account. Stores, legal entities, brands, workspace
  settings (incl. fiscal year start) and /settings/account are implemented
  (backend + UI).
- Password reset and self-service MFA enrollment remain pending; the
  backend requires MFA by default, with an explicitly enabled local password-only
  override; MFA secrets support local/test devfile keys only.
- React app and dashboard shell now exist. Workspace/entity directory, other provider
  connectors, ledger normalization, all business calculations and reporting APIs remain
  unimplemented. Chart/Map/P&L/Trends show explicit unavailable states, not mock data.
- Frontend browser/axe acceptance and full design-system rollout remain pending.
- Git repository now exists (initial commit fc7c69f); application work is untracked
  and the earlier prompts/AGENTS.md modification remains. No commits or pushes
  were made in this session. No CI, GitHub PR, AWS deployment or production resources.
- Docker PostgreSQL/Redis containers remain running; agent direct TCP access now
  works and was used for live checks. Docker pipe access was previously denied.
  Node installed here is 24.16.0; Node 22 is pinned in web/.nvmrc. Frontend
  dependencies are installed with a committed-ready package-lock.json.
- No live provider access, source fact verification or CA confirmation.

## Resume protocol

1. Read this file, ARCHITECTURE.md and the latest CHANGELOG.md entry.
2. Inspect current files and Git state if a repository has since been initialized.
3. Read only the next task's spec sections, register records and code.
4. Keep engineering inputs unchanged and omitted scope unimplemented.
5. Record actual commands/results and update status before ending the session.

## Deployment (2026-12-20)

- Office WSL server target: `deploy/docker-compose.server.yml` + `docs/runbooks/server-wsl.md`.
  Images build and the stack starts locally from scratch (migrations to 0037). Not yet deployed:
  next steps are the DuckDNS record, `deploy/server.env` on the server, data move and the edge
  Caddy site block (runbook sections 1-7). Runs as `RCI_ENV=local` (secrets adapters local-only).
- Pipeline: pull-based deploy from `main` every 2 min with health gate and rollback
  (`scripts/deploy.sh`, `deploy/rci-deploy.timer`), nightly backup (`scripts/backup.sh`,
  `deploy/rci-backup.timer`); install steps in runbook section 8. Needs PR #20 merged to `main`
  and branch protection on GitHub before the first server deploy.

### Server state (2026-12-21)
- `~/rci` on the office WSL server is a clone of `main` (f06a775 included). `edge` network created,
  `deploy/server.env` generated on the server (random Postgres password, `RCI_SITE_HOST`
  rama-rci.duckdns.org, feedback e-mail empty). Local DB restored there (5.9 MB dump, alembic
  0037, 20,073 raw payloads, store Phoenix Gravity Water Filters UK, role `app_rw`). Full stack
  built and healthy; `http://127.0.0.1:8080/api/v1/healthz` ok, SPA 200.
- Secrets copied into the api volume (2026-12-21); login answers 401/400 instead of 503. Only
  account in the restored DB is the synthetic TOTP user; invitations work but TOTP enrolment for
  invitees does not exist, so the owner set `RCI_LOCAL_PASSWORD_LOGIN=true` on the server (pilot).
  Follow-up: TOTP enrolment on invitation accept, then set the flag back to false.
- Live on the LAN since 2026-12-21: `https://rama-rci.duckdns.org` (DuckDNS -> 192.168.1.18) through the
  support-desk edge Caddy (its repo commit 1defe86 adds the host block and the external `edge`
  network); Let's Encrypt certificate via DNS-01, valid to 2027-03-21; `rci-deploy.timer` (2 min)
  and `rci-backup.timer` (02:00) enabled. Remote users reach it over Tailscale with a hosts entry
  `100.89.7.57 rama-rci.duckdns.org`.
- Removed from the server DB on 2026-12-21 (owner request): the `SYNTH Demo` workspace
  (`579fd7c4-…`), its `finance` role and the synthetic user's grant on it; only Phoenix Water UK
  remains. Local dev DB still has it (demo mode fixtures).
- Done 2026-12-21 (owner): `sudo` install of the deploy and backup timers
  (`palnice` has no passwordless sudo); DuckDNS record for the RCI host; commit the edge Caddy /
  compose change in the support-desk repo (`.tmp/support-desk-edge.patch`; local edits there are
  wiped by its own deploy on the next support-desk commit).


## 2027-01-02 — B2B edge-case fixes (branch `wp-31/b2b-edge-case-fixes`)
- 15 verified bugs fixed (8 API, 7 web), see CHANGELOG. Not fixed (risks / nits from the same sweep):
  import idempotency key ignores the defaults; ambiguous dealer names; unparsable sheet `Total`
  skips `TOTAL_MISMATCH`; receivables base read from current config; Indian FY / timezone
  conventions on VAT documents; `CustomerBody.currency` default INR; draft list shows VAT 0.00 when
  the rate is missing; HSN rate master has the same no-supersede shape as VAT rates had.
- Server still needs (owner): second user, approve STD 0.20, approve + post the 6 drafts.

## 2027-01-02 — November 2026 audit (live app) and app-side gaps (branch `wp-08/nov-audit-app-gaps`)
- Nov 2026 on the server: sales 136,527.10 GBP, ads 24,693.67, expenses 14,598.04, net profit
  null (COGS_MISSING). Missing data list for the owner's team: `.tmp/NOV_2026_missing_data.csv`
  and `.tmp/NOV_2026_amazon_sku_map.csv` (local, not committed): Amazon SKU map (36 SKUs, 0 in
  `cost.sku_map`), PGPE COGS, Amazon fee classification (11 codes unclassified), PayPal fee rule,
  Amazon VAT split, RPW store data, expense scope, B2B approvals, Nov stock count.
- Fixed in code (see CHANGELOG): removed free placeholder units out of units/COGS; fulfilment
  channel NULL for uploads; Amazon refund quantity + `return_condition` PENDING. After merge the
  Nov Amazon refunds batch (5 rows) must be undone and re-uploaded to pick up the quantities.
- Still open: the `wp-31/b2b-edge-case-fixes` PR (this branch stacks on it); owner confirms in
  Shopify admin that an `appstle_subscription_first_order` order ships only the paid items.

## 2027-01-02 — Issue hunt (4 reviewers, 3 verifiers) and Shopify fixes (branch `wp-12/shopify-ingestion-fixes`)
- 36 candidates, 28 confirmed; report with file:line and fix shapes in `.tmp/ISSUE_HUNT_REPORT.md`
  (local). Fix order agreed: Shopify ingestion (this branch), profit engine (P1, P2, P3, P4, P6,
  P8, P10), uploads (U1..U9), costing/alerts (C1, C2, C3, C4, C8).
- Fixed here: duplicate order-level refund rows (S1), closed-month orders re-mapped every run
  (S2), refunds/transactions beyond the query cap flagged (S3), removed units via
  `currentQuantity` (S4), null refund date no longer a 500 (S5).
- Server follow-ups (owner approval): delete the 4 duplicated `#order` refund rows on the UK
  store (trigger blocks DELETE; needs a one-off data fix), then re-check Nov refunded shipping.
- Branch stack: `wp-31/b2b-edge-case-fixes` -> `wp-08/nov-audit-app-gaps` -> this branch; open
  and merge the PRs in that order.

## 2027-01-02 — Profit engine fixes (branch `wp-08/profit-engine-fixes`)
- Fixed here: P1 cancelled-draft invoices counted as sales, P2 store-level refunds dropped from
  the products report, P4 MER on zero D2C sales, P6 payment-fee rules ignoring the gateway, P8
  refunds report capped at 2000 rows, P10 B2B cost batches in another currency ignored.
  Migration 0042 (gateway columns + backfill + view); heads = 1.
- Deferred: P3 courier actuals re-pricing closed months (own PR, late-fee pattern).
- Server follow-ups after merge: the 0042 backfill fills `payment_gateway` for existing orders
  from their raw payloads; the owner then creates gateway-specific payment-fee rules (e.g.
  `paypal`) where the general rule is wrong. Still open from earlier branches: delete the 4
  duplicated `#order` refund rows (owner-approved data fix); undo + re-upload the Nov Amazon
  refunds batch.
- Branch stack: `wp-31/b2b-edge-case-fixes` -> `wp-08/nov-audit-app-gaps` ->
  `wp-12/shopify-ingestion-fixes` -> this branch; open and merge the PRs in that order.

## 2027-01-02 — Marketplace upload fixes (branch `wp-23/upload-fixes`)
- Fixed here: U1 VAT split from the entity's approved STD rate, U2 zone abbreviations, U3
  later shipments join the imported order, U4 undone refunds no longer costed as returns, U5c
  advertising credits net per month, U6 store-level fee settlement links, U7 strict numbers,
  U9 A-to-z refunds. No migration.
- Server follow-ups after merge (owner approval): approve the UK entity's STD VAT rate (second
  user); undo + re-upload the Amazon UK Nov 2026 batches (refunds and fees first, then orders)
  so the VAT split, A-to-z refunds and settlement links apply. Still open: delete the 4
  duplicated `#order` refund rows; gateway-specific payment-fee rules; P3 courier closed months.
- Next PR per the issue hunt: `wp-09/costing-alerts-fixes` (C1, C2, C3, C4/U8, C8).
- Branch stack: `wp-31/b2b-edge-case-fixes` -> `wp-08/nov-audit-app-gaps` ->
  `wp-12/shopify-ingestion-fixes` -> `wp-08/profit-engine-fixes` -> this branch; open and
  merge the PRs in that order.

## 2027-01-02 — Costing and alerts fixes (branch `wp-09/costing-alerts-fixes`)
- Fixed here: C1 derived bundle batches survive a component import across a closed month, C3
  unchanged rows in a closed month are not PERIOD_CLOSED, C2 filtered alert runs clear only
  their stores, C8 per-rule alert windows and cleared-zero ad days, C4/U8 one ad spend source
  per store x day (`AD_SPEND_MEMO`). No migration.
- Branch stack: `wp-31/b2b-edge-case-fixes` -> `wp-08/nov-audit-app-gaps` ->
  `wp-12/shopify-ingestion-fixes` -> `wp-08/profit-engine-fixes` -> `wp-23/upload-fixes` ->
  this branch; open and merge the PRs in that order.

## 2027-01-02 — Courier late actuals (branch `wp-35/courier-late-actuals`)
- Fixed here: P3 - a courier charge matched after its order's month closed posts to the store's
  first open month net of the closed month's estimate; COURIER_PARTIAL is close-aware. No
  migration.
- Branch stack: `wp-31/b2b-edge-case-fixes` -> `wp-08/nov-audit-app-gaps` ->
  `wp-12/shopify-ingestion-fixes` -> `wp-08/profit-engine-fixes` -> `wp-23/upload-fixes` ->
  `wp-09/costing-alerts-fixes` -> this branch; open and merge the PRs in that order.
- Issue-hunt items still open after this: U10 (money-only Amazon refund counted as a PENDING
  return; owner decision), S3/S4/S5 Shopify items if not yet merged, server data follow-ups.

## 2027-01-02 — Server data fix (owner approved in session)
- Deleted the 4 duplicated order-level (`#order`) shipping-refund rows on the live Shopify UK
  store (S1 leftovers: 7.45, 37.70, 20.00, 25.90 GBP, recorded 2026-12-18; the originals of
  2026-12-17 stay). One transaction as the DB owner with `refund_event_no_change` paused and
  re-enabled; verified one row per refund and the trigger enabled afterwards. The merged S1 fix
  prevents new duplicates.
- Still waiting on the owner: second user to approve the UK STD VAT rate (maker != checker), then
  undo + re-upload the Amazon UK Nov 2026 transaction-report batches (refunds, fees, settlements,
  then orders); payment-fee rule: gateway for the existing Shopify Payments rule, an end date
  after 2026-12-31, and a PayPal UK rule with the owner's rate.

## 2027-01-02 — Courier PR CI fix; live payment-fee rule added (owner approved)
- `wp-35/courier-late-actuals` CI: the one failure (data-quality test hand-built row without
  `closed_at`) is fixed in the test; re-run the workflow.
- Live Shopify UK store: new payment-fee rule from 2027-01-01, open-ended, same rates as the old
  rule (1.5 % + 0.25 GBP, prepaid, any gateway). January 2027 estimates apply again.
- Still waiting on the owner: Shopify admin -> Settings -> Payments: is PayPal enabled? (Shopify
  labels 136 Nov orders `paypal`; if it is, a PayPal rule with the owner's rate); second user to
  approve the UK STD VAT rate (maker != checker), then undo + re-upload the Amazon UK Nov 2026
  transaction-report batches (refunds, fees, settlements, then orders).

## 2027-01-02 — UK VAT rates read from the seller tool (owner request)
- Seller-tool configuration (read-only, through the owner's browser): the Amazon UK & Europe
  account has "UK VAT rate" 20 % on all 138 products, VAT accounted from 2018-01-01, Amazon VAT
  Calculation Service on, Amazon fees VAT recoverable from 2024-08-01; its UK P&L books the VAT
  line entirely as "Marketplace facilitator VAT". The Germany account has 19 % per product and
  no Amazon.co.uk sales. No other UK rate or reduced rate exists there.
- Our `tax.vat_rate`: one row, STD 0.20 for Phoenix Water UK from 2026-04-01, open-ended,
  unapproved. The rate matches; the first ledger order is 2026-09-30, so the start date covers
  every order. Nothing to add or change; the row still needs a second user's approval (maker !=
  checker; one user exists). Facilitator-vs-seller VAT on Amazon UK stays a CA question (REQ-189
  regime history is not built yet).
