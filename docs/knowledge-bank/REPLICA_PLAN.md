# Plan — RCI web app as a complete working replica of the "RAMA Commerce Intelligence — Product Workbench" mockup (Shopify-first, IN / UK / US / EU)

## Context

The user wants the existing RCI app (`web/` React + `api/` FastAPI) to become a complete,
working replica of the mockup at `rama-commerce-workbench…chatgpt.site`, starting with Shopify
stores in four countries, with all mockup screen groups eventually.

Decisions (user, 2026-12-14):

- **UI first, then real data.** Phase 1 rebuilds every mockup screen in our app on a server-side
  synthetic demo dataset. Phase 2 feeds the same screens from real Shopify data.
- **All screen groups:** profit core, customers & inventory, reports & settings, and
  B2B / uploads / workbench.
- **Stores:** one Shopify store per entity: India INR, UK GBP, US USD, EU EUR, plus a
  **Consolidated** view converted with a **manually entered, dated FX table** (as in the mockup:
  "supplied rate, not live FX").

### Mockup facts (read over Chrome DevTools, 2026-12-14)

- **Code:** vanilla ES modules, about 800 KB in 30 files.
  - Key files: `model.js`, `calculations.js` (46 KB), `analytics.js`, `profit-workbench.js`,
    `operations.js` (87 KB, B2B), `settings.js` (76 KB), `customer-inventory.js`,
    `marketplace-imports.js`, `cost-rules.js`, `region-geography.js` (102 KB geo data),
    `styles.css`.
  - Data lives in localStorage plus a "shared team storage" backend; sign-in is through ChatGPT.
- **Shell:**
  - Left nav in 5 groups (below).
  - Entity switcher: Consolidated / India / UK / US / EU / Unassigned.
  - Reporting-data chips: All / Shopify / B2B / Other.
  - Also: store/account select, period (all dates / custom), Ctrl-K search, theme toggle.
  - Reporting currency: INR / GBP / USD / EUR.
  - Every screen shows its module/function ID (M02.01, CALC-xxx) plus "Screen contract" and
    "Feedback" buttons.
- **Data:** the synthetic data is India/INR only; the other entities show "No records match"
  with `—` (null, never 0).

| Mockup nav group | Screen (data-nav) | Our route (`web/src/routes.ts`) | Owning WP |
|---|---|---|---|
| Shopify & B2B | Business overview (SCR-120): KPI strip, 5 period tiles, tabs Overview/Chart/P&L/Regions/Trends/Order items, product table with group-by (11 dims), columns, CSV/XLSX | `/profit/tiles` (+ SCR-010..017) | WP-08, WP-32 |
| | B2B invoices & credits SCR-124, customers SCR-122, collections SCR-125 (+ SCR-123/126/127/128 tabs) | `/b2b/*` | WP-31 |
| | Customer economics SCR-050 (LTV, cohorts, repeat, replenishment) | `/customers/ltv` (+ SCR-051/052) | WP-14 |
| Profit & operations | Profit & loss SCR-013: Compat ↔ Contribution view, period grid, heatmap, compare, about 14 breakdown sections | `/profit/pnl` | WP-08, WP-34 |
| | Products & COGS SCR-020 (+ COGS batches, landed cost, import/export, bundles, feeds = SCR-021..025, cost policies with draft → preview → apply → revision history) | `/products*` | WP-09 |
| | Expenses & fees SCR-030 (+ variable, fee mapping, refunds, payment fees, order rules = SCR-031/032/034) | `/expenses/*`, `/settings/fees` | WP-10, WP-07 |
| | Shipping & fulfilment SCR-033 | `/settings/shipping-profiles` | WP-13, WP-35 |
| | Inventory planner SCR-060, Purchase orders SCR-061 (+ suppliers, inbound, history, sourcing, settings = SCR-062..065, SCR-137) | `/inventory/*` | WP-15 |
| | Exceptions SCR-076 (+ Money Back SCR-070..073, alert routing SCR-077) | `/alerts`, `/moneyback/*` | WP-16, WP-17 |
| Manual marketplaces | Amazon / Walmart uploads (**"MOCK-138", not in register**) | new | CC needed |
| | Uploaded reporting SCR-090 | `/channels/{channel}` | WP-23 |
| Reports & settings | Reports & exports SCR-110 (+ cashflow SCR-112, accounting export, diagnostics, help, lineage drawer SCR-129, freshness bar SCR-130) | `/reports*` | WP-11, WP-25, WP-34 |
| | Stores & data sources SCR-100, Account settings SCR-101 (Entity / Tax / Calculation / Inventory / Retention / Privacy / Marketplaces tabs, edit with impact preview, versions) | `/settings/connectors`, `/settings/account` | WP-04, WP-12 |
| | Shared storage & migration (**"MOCK-139", not in register**) | becomes Users SCR-115 plus a backup/export page | WP-03 |
| Product workbench | Module catalogue, Scenario lab, Calculation workbench, Module feedback (M14, not in register) | new | CC needed |

### Repo today (STATUS.md, 2026-10-20)

- **Built:**
  - Auth with MFA, RBAC, audit.
  - Workspace settings, stores, legal entities and brands (migrations 0001–0006).
  - Multi-store Shopify raw import into `ing.raw_payload`: products, variants, inventory, and
    the last 60 days of orders.
  - Design tokens and `components/ui/*` primitives (Money, Tile, PeriodTiles, Heatmap,
    ColumnPicker, GroupBy, ChannelChips, EntitySwitch, …).
  - `routes.ts`: 70 in-scope screens.
- **Not built:** ledger normalization (WP-06), financial engine (WP-07), any reporting API.
  `Dashboard.tsx` shows `—` placeholders. `App.tsx` uses hand-rolled path state and does not yet
  read `ROUTES`.

### Conflicts with project rules (handled in the plan; the first two need change control)

1. **Screens outside the register** (P1 `check_register` failure, AGENTS "unclear register entry
   → BLOCKER"): MOCK-138 (Amazon/Walmart manual uploads), MOCK-139 (shared storage), and the
   M14 workbench screens. They need a WP-30 change-control entry (CC-001) and a human-approved
   register update. They are not built until then.
2. **Mockup label "Sellerboard-compatible"**: P0 vendor-name rule. Ours stays **"Compat mode"**.
3. **Mockup sign-in and storage**: ChatGPT sign-in, localStorage and "shared team storage" are
   mockup artefacts. We keep our own auth/MFA and PostgreSQL, so nothing lives only in the
   browser.
4. **B2B IRN / e-way bill**: record-only reference fields. No generation or filing (AGENTS rule 17).
5. **ROAS / POAS / MER need ad spend** (CALC-030/031/059/079). The Shopify phase takes spend only
   from CSV import flagged ESTIMATE, until WP-37 read connectors exist. No campaign analytics.
6. **Region map geo data**: use public-domain Natural Earth boundaries, not the mockup's file,
   with the licence recorded in `web/src/design/ASSETS.md`.
7. **PII in saved reference snapshots**: the mockup banner contains staff e-mail addresses, and
   `scan_cassettes.py` scans `docs/`, so they are redacted before saving.

## Tech stack (ADR-001, pinned in `uv.lock` / `web/package-lock.json`)

| Layer | Technology | Status in repo |
|---|---|---|
| Frontend | React 18.3, TypeScript 5.9 strict, Vite 6, `lucide-react` icons, `decimal.js` (render-only rounding) | installed |
| Web tests | Vitest 5, Testing Library, jsdom, axe-core; Playwright (e2e) | Vitest suite installed; Playwright not yet |
| API | Python 3.12, FastAPI 0.115, Pydantic settings, Uvicorn | installed |
| Data access | SQLAlchemy 2: asyncpg at runtime (role `app_rw`, RLS), psycopg for migrations; Alembic | installed |
| Database | PostgreSQL 16, one schema per context, row-level security on `workspace_id` | running (Docker) |
| Cache / queue | Redis 7 (rate limits now); arq worker and scheduler with jobs mirrored in `platform.job` | Redis installed; **arq not yet** (M9 needs it) |
| Security | Argon2id passwords, TOTP / e-mail MFA, hashed server sessions, CSRF, `cryptography` devfile secret envelopes | installed |
| Backend tests | pytest, pytest-cov, httpx, Hypothesis (invariants), ruff (incl. DTZ), mypy, schemathesis | pytest/ruff installed; **Hypothesis, mypy, schemathesis to add** |
| Cloud (later; humans apply) | AWS ap-south-1 (DR ap-south-2): S3 + CloudFront SPA, ECS Fargate api / worker / scheduler, RDS PG16 Multi-AZ, ElastiCache, Secrets Manager, Terraform | code only |

New dependencies the replica needs (each needs approval in its milestone PR, per AGENTS):

- **Hypothesis**: invariants.
- **`arq`**: Shopify bulk and normalization jobs (M9).
- **`openpyxl`**: server-side XLSX exports (M4/M7).
- **Router**: `react-router` (M1), or a ~40-line `ROUTES` lookup if not approved.
- **Charts**: none needed; hand-built SVG (`Heatmap.tsx` pattern) keeps the bundle small.
- **Playwright**: e2e tests.

## HLD — high-level design

```
Browser (React SPA, port 5173 local / CloudFront later)
  │  same-origin /api/v1 (cookie session + CSRF, X-Workspace-Id)
  ▼
FastAPI modular monolith  ── one process, contexts as packages ───────────────────────────
  workspace (auth, RBAC, entities, stores, FX)   ingestion (Shopify adapter, raw store)
  ledger (normalized facts, revisions)           costing (COGS, policies, fees, shipping)
  profit (P&L engine, tiles, compat/CM)          reporting (exports, presets, lineage)
  customers · inventory · alerts · moneyback     b2b · tax (posted-doc immutability)
  platform (DB, audit, errors, health, jobs)
  │                              │                                 │
  ▼                              ▼                                 ▼
PostgreSQL 16                 Redis 7                       arq worker / scheduler
 ws · ing · ledger · cost ·   rate limits, job queue        Shopify bulk sync, normalize,
 profit · cust · inv · alert                                 replay, scheduled reports
 · b2b · tax · rep · platform                                (no external writes)
  ▲
  └── Shopify Admin GraphQL (read-only scopes, per-store credential_ref) ── 4 stores IN/UK/US/EU
```

Data flow (replay-safe, read-only):

1. **Ingest:** Shopify → `ing.raw_payload` (append-only, content-hash idempotent, PII
   allow-list). Exists today.
2. **Normalize:** raw → `ledger.*` facts in store currency and timezone, with `ledger.revision`
   for corrections. Late changes post to the earliest open period.
3. **Cost:** `costing` attaches COGS (batch / weighted / FIFO), fees (mapped, otherwise
   Unclassified), shipping and gateway profiles, and allocated expenses. A missing cost stays
   null plus a flag.
4. **Profit:** a pure `profit/domain` computes P&L lines, tiles, series and groups from facts.
   FX conversion happens only here, recording the `currency_rate.id` used.
5. **Serve:** `/api/v1/*` JSON, with money as 4-dp strings plus currency. The SPA renders
   through `<Money>` and `<When>` and does no money arithmetic.
6. **Demo:** the demo workspace has synthetic `ledger.*` rows seeded by script and skips
   step 1. Steps 3–5 are identical for demo and real data.

Cross-cutting:

- Authorization: workspace RLS in Postgres, plus product × market scope in the repo layer.
  Out-of-scope reads return 404.
- `platform.audit_log` on every mutation.
- Error envelope with `trace_id`.
- The demo workspace blocks all writes.
- A data-quality / freshness bar on every screen.

## LLD — low-level design

**Backend package layout** (each context:
`api/src/app/<ctx>/{domain,service,repo,api}`; `domain` imports no framework code)

- **`ledger`**
  - Tables (migration 0007):
    - `ledger.order`: id, workspace_id, store_id, channel, external_id, placed_at
      timestamptz, period_key, status, currency, …
    - `ledger.order_line`: sku, qty, gross, discount, tax, net (`NUMERIC(18,4)` + currency).
    - `ledger.refund`: principal, tax, shipping, restock flag, `refund_principal_in`.
    - `ledger.fee_event`: fee_code, mapped_category | Unclassified, amount, currency.
    - `ledger.ad_spend_day`: account, spend_source, ESTIMATE flag.
    - `ledger.revision`: entity, prior hash, reason.
  - Service: `upsert_facts(batch)`, idempotent on content hash.
- **`workspace` additions:** `ws.currency_rate` (from, to, rate `NUMERIC(20,10)`, valid_on,
  source=manual, entered_by), plus `GET/POST /fx-rates` (users.manage, audited).
- **`costing`**
  - Tables: `cost.cogs_batch`; `cost.cost_policy` + `cost.cost_policy_revision` (draft /
    active, effective range, scope SKU/channel); `cost.channel_fee_map`;
    `cost.shipping_profile`; `cost.expense`.
  - Service: `preview_policy(draft) → impact diff`, `apply_policy`, `restore(revision)`.
- **`profit/domain`** (pure functions, `Decimal`)
  - `pnl_lines(facts, view=compat|cm) → [Line(code, amount|None, flags, lineage)]`
  - `tiles(facts, anchor, tz) → Today / Yesterday / MTD / Forecast / LastMonth`
  - `group(facts, dim) → rows`; `series(facts, granularity)`; `compare(a, b)`
  - `ratios`: margin, ROI, ROAS, POAS, MER as ratio of sums (zero denominator → None).
- **`profit/api`** (all `GET`)
  - `/profit/summary`, `/profit/tiles`, `/profit/pnl`, `/profit/series`, `/profit/trends`,
    `/profit/regions`, `/profit/products`, `/profit/order-items`, `/lineage/{metric}`.
  - Query model `ReportFilter`: entity_id | consolidated, channel[], store_id[], from, to,
    currency, group_by, compare, granularity.
  - Example response fragment:
    `{"metric":"net_profit","amount":"116086.8900","currency":"INR","flags":[],"lineage_id":"…"}`.
- **`reporting`:** export builder (CSV/JSON/XLSX), `rep.report_preset`, `rep.report_run`.
  - Large exports run as arq jobs.
- **Later milestones** (same pattern): `customers`, `inventory`, `alerts`, `moneyback`, `b2b`,
  `tax`.
  - B2B posted documents are immutable via DB trigger and `REVOKE DELETE`.
  - Profit reads B2B only via `b2b.v_posted_sales_fact`.
- **`ingestion/shopify` (M9):** a bulk-operation job.
  - Downloads JSONL into `ing.raw_payload`, then the normalizer maps it to `ledger.*`.
  - Webhooks are HMAC-verified and enqueue the normalizer.
  - Payouts and balance transactions provide actual gateway fees, which replace estimates
    (CALC-105).

**Frontend layout**

```
web/src/
  App.tsx            session, workspace, ShellLayout + router from ROUTES
  shell/             Sidebar(5 groups) · TopFilters(entity, channel chips, store, period,
                     currency) · CommandSearch(Ctrl-K) · ScreenContractDrawer · LineageDrawer
  state/filters.ts   one ReportFilter context; serialized to URL query (shareable views)
  api/               typed clients per context (profit.ts, costing.ts, …) on top of api.ts
  pages/profit/      Overview (KpiStrip, PeriodTiles, ViewTabs, ProductTable) · PnL · Channel
  pages/costs/       Products, CogsBatches, LandedCost, Policies, Expenses, Shipping, Fees
  pages/customers/ inventory/ alerts/ reports/ settings/ b2b/
  components/ui/     existing primitives (Money, Tile, Heatmap, ColumnPicker, GroupBy, …)
  design/            tokens.css (mockup look), app.css, themes/rama.css
```

- **Rendering rules:** all amounts go through `<Money value currency>` and all times through
  `<When value tz>`. Null renders as "—" with a flag badge, never 0.
- **State:** server data per screen through a small `useApi(key, fetcher)` hook (abort on
  filter change). No global store library.
- **Accessibility and mobile:** 44 px touch targets, 390×844 layouts for tiles, P&L, alerts
  and B2B entry; axe runs on every route.

## Approach

**Write the calculations once, server-side.** The demo dataset is synthetic *ledger facts*
loaded into a `demo_mode` workspace. The same profit engine and reporting API then serve both
demo and real data. Phase 2 only adds Shopify → ledger normalization; screens do not change.

Domain math follows the cookbook, golden vectors and money rules:

- `Decimal` only; 4-dp strings on the wire; null for missing data, never 0.
- `engineering/reference_calcs.py` is the oracle; every calc is replayed in
  `api/tests/golden/test_vectors.py`.
- The mockup's `calculations.js` is used only as a behavioural reference (labels, layout,
  null handling), never as a source of formulas.

Each milestone is one branch `wp-XX/<slug>`, at most one migration, with tests and gates (see
Verification). Milestones run in this order because each needs the one before.

### M0 — Reference capture and change control (no app code)

- Save a screen-by-screen reference of the mockup, captured over the existing Chrome DevTools
  session:
  - one screenshot (desktop 1440 and mobile 390×844), DOM text, table columns and action list
    per screen and tab, into `docs/ux/mockup/<screen>.md|png`;
  - staff e-mails replaced with `@example.test`.
- Write `docs/ux/mockup_gap_matrix.md`: mockup element → register SCR/F/REQ/CALC → WP → status.
- Draft change-control entry CC-001 (MOCK-138 uploads, MOCK-139 storage/backup, M14 workbench) in
  `docs/governance/`, flagged BLOCKER pending human approval. No register edits by the agent.

### M1 — App shell parity (WP-02 remainder, WP-32, WP-33)

- `web/src/App.tsx`: replace hand-rolled path state with a router driven by `ROUTES`, so all
  70 screens are reachable and unbuilt ones render `pages/Stub.tsx`.
  - Adding `react-router` is a new dependency and needs approval; otherwise keep a small
    `ROUTES` lookup with `history.pushState`.
- Shell matching the mockup, reusing `components/ui` (Sidebar, EntitySwitch, ChannelChips,
  PeriodTiles, DataQualityBarSlot):
  - 5 nav groups (renamed to the mockup's groups) with module tags;
  - entity switcher (Consolidated / India / UK / US / EU from `ws.legal_entity`);
  - channel chips, store select, period picker (server-computed store-timezone boundaries);
  - reporting-currency select, Ctrl-K screen search, theme toggle;
  - a "Screen contract" drawer listing the screen's F/REQ/CALC IDs from the atlas.
- Visual tokens tuned to the mockup in `web/src/design/tokens.css` and `app.css` (tokens only).

### M2 — Ledger core and demo dataset (WP-06, WP-07 part, WP-04)

- Migration `0007_ledger_core`:
  - `ledger.order`, `ledger.order_line`, `ledger.refund`, `ledger.fee_event`,
    `ledger.ad_spend_day`, `ledger.revision`;
  - `ws.currency_rate` (`NUMERIC(20,10)`, dated, manual source);
  - `cost.cogs_batch`, `cost.cost_policy` (with revisions);
  - money columns `NUMERIC(18,4)` plus `currency`; `workspace_id` and RLS everywhere; additive.
- `api/src/app/ledger/{domain,service,repo}` with content-hash idempotent writes.
- `scripts/seed_demo_ledger.py`: a deterministic synthetic generator for 4 stores
  (IN INR / UK GBP / US USD / EU EUR):
  - products like the mockup's gravity filters, cartridges and candles with synthetic SKUs;
  - about 12 months of orders, refunds, gateway fees, shipping, ad spend (ESTIMATE) and
    COGS batches;
  - FX rows for consolidation;
  - loaded into the existing read-only demo workspace.

### M3 — Profit engine and reporting API (WP-07, WP-08, WP-32, WP-34, WP-36 FX part)

- `api/src/app/profit/domain`:
  - CALC set for sales, refunds (single-count, rule 12), fees, COGS (`cogs_missing`
    → null), shipping, ads, gross/net profit, margins as ratio of sums;
  - ROAS / POAS / MER, period tiles (Today / Yesterday / MTD / forecast run-rate /
    last month), compare/YoY;
  - Compat ↔ Contribution P&L (compat == CM net profit, GV-074);
  - FX consolidation storing the `currency_rate.id` lineage.
- `/api/v1/profit/{summary,tiles,pnl,series,trends,regions,products,order-items}` with
  query params: entity, channel, store, period, currency, group_by (11 dimensions), compare,
  granularity.
  - All money as 4-dp strings with currency; error envelope; scope filter in the repo layer.
- Lineage endpoint behind every number (SCR-129) and freshness/completeness (SCR-130).

### M4 — Profit screens (WP-08, WP-34)

- Business overview (SCR-120 with SCR-010..017):
  - KPI strip, 5 period tiles with "More · P&L" popover and "Choose tile metrics";
  - Chart, P&L, Regions map, Trends, Order items tabs;
  - product performance table with group-by, column picker, pagination, CSV/XLSX.
- Profit & loss (SCR-013): breakdown sections, period grid, heatmap, compare, CALC chips that
  open lineage.
- Uploaded / channel view SCR-090 (same layout, channel filter).

### M5 — Costs (WP-09, WP-10, WP-13, WP-35, WP-07)

- Products & COGS:
  - list and filters, COGS batches (period / weighted / FIFO), landed cost;
  - import/export, bundles, recurring feed (fixture-only).
- Cost policies: draft → preview impact → apply → revision history → restore.
- Expenses: indirect, variable/tag, fee mapping (Unclassified kept in totals), refunds report,
  payment-fee table, order inclusion rules.
- Shipping / pick-pack / gateway profiles: Sum/Highest bands, RTO/COD.

### M6 — Customers, inventory, exceptions (WP-14, WP-15, WP-16, WP-17)

- LTV, cohorts, repeat customers, replenishment due. No attribution.
- Inventory planner:
  - stock and value, velocity, days of stock, reorder, missed profit;
  - POs, suppliers, inbound, stock history, sourcing, planning settings.
- Alerts / exceptions, Money Back tabs, alert routing.
  - Ad alerts are spend-only.

### M7 — Reports, settings, cashflow (WP-11, WP-25, WP-04, WP-03)

- Reports catalogue: presets, preview, CSV/JSON/XLSX, column choice, run history, scheduled
  (preview only, no e-mail), schema ZIP.
- Cashflow ledger and accounting export (file only, no CON-27 write).
- Stores & data sources (extends `Channels.tsx`).
- Account settings with the 7 tabs, edit with impact preview and version history (extends
  `AccountSettings.tsx`).
- Users (exists) plus backup/export of permitted data (in place of MOCK-139).

### M8 — B2B (WP-31)

- Customer master, invoice entry (mobile), invoice and credit-note list.
- Maker ≠ checker post; posted documents immutable; debit notes and partial credits.
- Receivables and collections (aging, TDS, MSME flag, ECL).
- Import with `validate_only` → `commit`; salesperson performance.
- Tax masters: HSN rates, with 422 `HSN_RATE_MISSING`.
- Export invoices: LUT and realisation as reference fields only.
- Profit reads B2B only via `b2b.v_posted_sales_fact`.

### M9 — Real Shopify data for IN / UK / US / EU (WP-12, WP-35, Phase 2)

- Normalize `ing.raw_payload` → ledger:
  - orders, lines, refunds, discounts, shipping, taxes (regime from
    `ws.marketplace_tax_regime_history`), gateway fees, Shopify Payments payouts;
  - bulk operations for history beyond 60 days; webhooks with HMAC; replay from raw.
- Per-store currency and timezone from `ws.store`. Consolidated view uses the manual FX table
  (M2).
- Parallel-run reconciliation versus Shopify admin totals per store (WP-34).
- **Needs a human:** app installs and credentials for the 4 stores
  (`docs/runbooks/local-shopify.md`), which an agent never handles. Open DISC-10 and DISC-29 are
  listed as BLOCKERS.

### M10 — Gated by change control (after CC-001 approval only)

- Amazon / Walmart manual CSV uploads with validation, duplicate check and settlement
  reconciliation.
- M14 workbench: module catalogue, scenario lab, calculation workbench, feedback.

## Critical files

- **Web:**
  - `web/src/App.tsx`, `web/src/routes.ts` (read only; generated);
  - `web/src/components/ui/*` (reuse), `web/src/design/{tokens,app}.css`;
  - new `web/src/pages/<area>/*`, `web/src/api.ts` (typed clients).
- **API:**
  - new `api/src/app/{ledger,profit,costing,customers,inventory,alerts,reporting,b2b,tax}/{domain,service,repo,api}`;
  - `api/src/app/main.py` (router registration), `api/src/app/errors.py` (new codes).
- **Migrations:** `api/alembic/versions/0007_ledger_core.py` onward, one per milestone PR.
- **Scripts and docs:**
  - `scripts/seed_demo_ledger.py`;
  - `docs/ux/mockup/*`, `docs/ux/mockup_gap_matrix.md`;
  - `docs/knowledge-bank/{STATUS,CHANGELOG,ARCHITECTURE}.md`.
- **Reuse:**
  - `components/ui/Money.tsx` (HALF_EVEN render), `When.tsx`, `Heatmap.tsx`,
    `PeriodTiles.tsx`, `ColumnPicker.tsx`, `GroupBy.tsx`;
  - `platform/audit.py`, `platform/database.py` (transaction-local workspace scope),
    `workspace/api/deps.py` (permission and demo write guards), `ingestion/service/shopify.py`
    (raw records for M9).

## Verification (each milestone)

- **Register and calcs:** `python engineering/check_register.py`;
  `python engineering/reference_calcs.py` (155/155).
- **Backend tests:** `uv run pytest -q --cov=api/src/app` (90 % ledger/profit/costing/b2b/tax,
  80 % others), golden vectors for the milestone's CALCs, `test_invariant_*` Hypothesis checks,
  and REQ-marked tests.
- **Migrations:** `uv run alembic -c api/alembic.ini upgrade head`, then `downgrade -1`, then
  `upgrade head`; `heads` == 1.
- **Lint:** `uv run ruff check …`.
- **Web:** `cd web && npm test && npm run build`; Playwright journeys and axe on the new routes
  at 1440 px and 390×844.
- **Visual parity:**
  - run the app (`docs/runbooks/local-frontend.md`, port 5173);
  - compare each screen against `docs/ux/mockup/<screen>.png` side by side over the Chrome
    DevTools session;
  - check the gap-matrix row and the null states ("—", never 0) for UK/US/EU with no data.
- **Real data (M9):** per-store totals reconcile with Shopify admin for a chosen date range.
- **Records:** update STATUS.md and CHANGELOG.md with exact outputs.
