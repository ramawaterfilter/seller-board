# Session history

## 2026-10-12 — project inspection and first foundation slice

The input folder was a specification/research package without runtime code or
Git metadata. Created the persistent knowledge bank and automatic reading protocol,
draft discovery/freeze artefacts, FastAPI startup/settings/health/errors, local
dependency compose file, toolchain and focused foundation checks.

Baseline: scope register passes; reference runner reports 155/155 vectors pass.
Windows default CP1252 caused the original script runs to fail; rerunning with
UTF-8 environment settings succeeds. Engineering inputs were left unchanged.

Final checks (all exit 0):

- `python engineering/check_register.py` with UTF-8 environment: register v0.3,
  172 features, 193 requirements, 80 screens, 114 calculations, 31 connectors,
  36 work packages, 155 golden vectors. Existing note: CALC-046 is cross-cutting.
- `python engineering/reference_calcs.py` with UTF-8 environment: 155/155 pass.
- `uv sync`: installed 24 packages and generated uv.lock using Python 3.12.10.
- `uv run --no-sync ruff check api/src api/tests --fix`: two import ordering
  issues fixed, zero remaining.
- `uv run --no-sync pytest -q`: 11 passed, one warning in 2.62 seconds. Includes
  both original engineering gates as subprocess checks after document changes.
  Warning is Starlette's use of a deprecated AnyIO BlockingPortal alias.

The managed filesystem denied uv's default user cache on a later invocation;
checks succeeded with UV_CACHE_DIR set to the workspace `.tmp/uv-cache`.
No database containers, migrations, coverage, frontend, Git/CI or deployment
checks were run. Full WP-01 and WP-03 acceptance remains pending.

## 2026-10-12 — WP-03 database, authorization and audit foundation

Added PostgreSQL 16 foundation DDL/migration for identity, workspace scope, sessions,
MFA, audit and durable jobs. Added app_rw grants, workspace RLS, composite role
workspace foreign keys and append-only audit triggers/partition. Added async
database transactions, grant query and transactional audit service. Wired lifespan
resource cleanup and readiness to PostgreSQL migration state and Redis; connection
failures are sanitized and bounded. Added environment example and database runbook.

Validation: uv sync succeeded (SQLAlchemy/Alembic/psycopg/asyncpg/Redis in uv.lock).
25 tests passed, 4 real PostgreSQL tests skipped, one existing Starlette/AnyIO
deprecation warning; latest full run took 1.47 seconds. Ruff passed for application,
tests and Alembic. Alembic has exactly one head, 0001_foundation. Offline upgrade
SQL generation succeeded. Test subprocess gates include register integrity and
155/155 reference vectors.

Live upgrade/downgrade/upgrade and DB security checks NOT RUN: Docker Linux pipe
missing; starting Docker Desktop did not expose the engine and opening its Windows
service was denied. No SQLite or in-memory database substitute was used. No
provider/AWS calls, deployments, commits, pushes or existing work reversions.
Git is now initialized externally (fc7c69f); application files remain untracked.

Next: enable the local Docker engine, verify migration/security on rci_test_foundation,
then implement authentication/MFA/sessions and API authorization dependencies.

## 2026-10-12 — Docker available, agent access denied

The user reported Docker available. `docker info` and `docker ps` now fail with
permission denied on the Docker Desktop Linux named pipe. Elevated docker info
was rejected because sandbox_approval is disabled in the managed approval policy.
Direct localhost checks for 5432/6379 timed out; .env does not exist. No containers
or database migrations were started in this session.

Added scripts/Verify-Local.ps1 for execution in a normal local terminal: starts
only project PostgreSQL/Redis, applies local migration, creates the dedicated
test database if absent, runs checks and restores prior process environment.
It does not overwrite .env, remove data or contact AWS/providers. Script execution
and live database checks remain pending; syntax is checked separately.

## 2026-10-12 — live database verification passed (user terminal)

The user executed Verify-Local.ps1 and supplied its complete success output:
sellerboard-postgres-1 and sellerboard-redis-1 healthy; dependency sync complete;
29 tests passed, none skipped, in 2.68 seconds; Ruff all checks passed;
0001_foundation is the single Alembic head. Script reported local migration and
checks completed, containers remain running.

This resolves the prior live migration/test blocker: all four PostgreSQL checks
ran, including the fixture's upgrade/downgrade/re-upgrade. The existing
Starlette/AnyIO BlockingPortal deprecation warning is non-failing. Evidence is
user terminal output, not an agent rerun. API-server readiness against the real
services, coverage and full WP-03 acceptance are still pending. Next: auth/MFA.

## 2026-10-12 — local authentication and API permissions implemented

Implemented POST auth/login, POST auth/mfa/verify, GET me, GET auth/permissions
and POST auth/logout. Passwords use Argon2id; required TOTP MFA uses encrypted
secrets, one-step drift, replay rejection and serialized verification. Email OTP
is pluggable, keyed/expiring/single-use and tested with an in-memory mailbox;
real delivery defaults to unavailable. Added persistent failures/cooldowns and
Redis account/IP limits. Correct passwords do not reset failed MFA attempts.

Sessions use opaque tokens with DB digests, rotation, expiry, active-user checks,
CSRF-protected logout and HttpOnly cookies. Workspace membership precedes scoped
database access; product/market/function denial and demo write protection are
tested. Added global auth audits, no-store responses and OpenAPI error envelopes.
Fixed shared audit insertion to allocate a sequence ID rather than require
SELECT through RETURNING on a globally unreadable auth event.

Added migration 0002_authentication and applied it to rci_local. Dedicated test
DB fixture exercised upgrade/downgrade/re-upgrade. Agent TCP access to both local
services works now. No AWS, live email/provider calls, credentials or production
resources were used. No commits or pushes; pre-existing work preserved.

Final full command: uv run --no-sync pytest -q --cov=api/src/app
--cov-report=term-missing --tb=short with synthetic RCI_TEST_DATABASE_URL.
Exit 0: 57 passed, none skipped, one existing AnyIO/Starlette deprecation warning,
25.97 seconds. Backend line coverage 97%; auth service 94%, auth API 100%.
Coverage is configured for thread/greenlet concurrency; absent greenlet tracing
initially produced an incorrect low report. Ruff check of api/src, api/tests,
api/alembic and scripts/initialize_local_auth.py passes. Alembic head:
0002_authentication (one). Register gate and all 155 vectors pass in the suite.

Local setup documented in docs/runbooks/local-authentication.md. Interactive
seed helper prompts for a synthetic password, generates git-ignored key/enrollment
files, and preserves an existing user. Syntax and remote/short-password guards
checked; interactive provisioning itself was not exercised end to end. Mypy and
frontend checks were not run. AWS/Vault auth secrets, live email, login/reset UI,
remembered-device policy, self-service enrollment and invitations remain pending.

Next: user invitations / scoped role management, then durable jobs/privacy/telemetry
to complete the remaining WP-03 foundation. All requirements remain UNACCEPTED.

## 2026-10-12 — local frontend foundation

User asked how to access the frontend, then explicitly requested building it.
Added React 18 / strict TypeScript / Vite app, pinned npm dependencies/lockfile,
Node 22 target (.nvmrc), and development server on 127.0.0.1:5173 with a same-origin
/api proxy to port 8000. No backend/CORS/schema changes.

Implemented credential/TOTP forms, MFA challenge handling, cookie session
restoration, workspace chooser, live scoped permission display and CSRF logout.
Credentials, identity and CSRF stay in memory; only theme preference persists.
API requests have 15-second deadlines, no-store and sanitized errors.

Built dark/light responsive shell, seven in-scope navigation groups (unbuilt modules
disabled), channel/period controls, five coloured period tiles, missing-data views,
product/order empty tables, and native modal provenance/data-quality drawer.
Mobile has horizontally scrolling tiles with explicit previous/next controls.
Disconnected preview is available without enrollment and grants no API access.
Workspace names use numbered IDs pending a directory API. All financial values
remain unavailable; no mock money, source facts or client financial calculations.

Commands: npm view for selected dependency versions; npm install --no-audit
--no-fund (72 packages). npm reported esbuild postinstall blocked by its script
policy; build nevertheless succeeded with the installed platform binary. Final
npm run build exited 0: strict TypeScript passed, Vite 6.4.4 transformed 1923 modules
and emitted dist (JS 181.92 kB / gzip 56.70 kB; CSS 16.93 kB / gzip 4.12 kB).
Used installed Node 24.16.0; Node 22 remains the delivery target. No tests were
added/run, no browser/axe journeys, no backend rerun, no deployment/commit/push.

Added docs/runbooks/local-frontend.md, README startup commands, auth guide link,
and continuity notes. Full WP-02/03 acceptance remains pending. Next: requested
browser/axe acceptance checks, WP-03 invitations/roles and WP-04 workspace directory;
then reporting ingestion/calculations. Dashboard currently provides layout only.

## 2026-10-12 — diagnosed local API 503

Read running localhost responses: /api/v1/me returned DATABASE_UNAVAILABLE,
and /api/v1/readyz reported postgres/redis not_configured. Root .env was absent.
Copied .env.example to git-ignored .env with an existence guard. Did not stop the
user's API process; it needs restart to load settings. Local auth key/enrollment
artifacts are absent; interactive initialization remains necessary before login.
No code changes or test runs. Post-restart readiness is not yet confirmed.

## 2026-10-12 — removed authenticator step for current local login

User explicitly requested this temporary change. Added local_password_login setting
(default false) with a startup restriction to local; enabled current .env without
printing its contents or changing other values. Password verification now issues
an opaque cookie session directly when enabled, resets failure state, invalidates
pending challenges, rotates an existing session and records password_local audit.
Password-only sessions store null mfa_verified_at; session lookup accepts them only
while the local override is enabled. No migration or fake MFA timestamp.
MFA routes continue to load encryption keys when needed; password-only login needs
no MFA key. Frontend supports both response types and shows the real session method.

npm run build passed (strict TS + Vite; JS gzip 56.74 kB). Ruff formatting applied
to affected Python files. Backend syntax compilation and Ruff checks are recorded
by the current turn; no tests added/run and no real password/login attempt made.
Restart API after .env changes, then return from MFA to the credentials form.
To restore MFA set RCI_LOCAL_PASSWORD_LOGIN=false and restart; password-only
sessions will be rejected. Updated runbooks, status, architecture and decisions.

## 2026-10-12 — Shopify connection planning

User asked how to connect this app to Shopify. Read CON-05 contract and current
official Shopify app creation/auth/access-scope documentation. New apps use Dev
Dashboard; client credentials grant requires app/store in the same organization,
otherwise choose the appropriate merchant authorization flow. Connector/sync/UI
remain unbuilt, DISC-10/29 are still open, and no real store/credentials/data were
accessed. Proposed first slice is read-only products/inventory/orders sync with
secrets kept on the backend; reporting/profit needs subsequent calculation work.
Store domain and ownership clarification needed before selecting the auth path.
Sources: https://shopify.dev/docs/apps/build/dev-dashboard/create-apps-using-dev-dashboard
and https://shopify.dev/docs/apps/build/authentication-authorization/client-credentials-grant
and https://shopify.dev/docs/api/usage/access-scopes . No code changes/test runs.

## 2026-10-20 — WP-03 invitations and scoped roles (F-A06 / REQ-006 / SCR-115)

Continued WP-03 with the users/invitations slice, backend then frontend.

Backend: migration 0004_user_invitations adds `ws.invitation` (email CITEXT,
role_name, grants JSONB, unique token_hash, status pending/accepted/revoked/
expired, 7-day expires_at, revision) with a partial unique index on pending
emails, RLS workspace isolation plus a lookup policy keyed on
`app.invitation_lookup` so the accept path can find a row by token hash before
the caller's workspace is known, and app_rw DELETE on `ws.permission_scope`.
Service layer (`workspace/service/users.py`) exposes a 25-entry function
catalogue (incl. `*`), grant normalisation, a maker/checker guard that rejects
self-granting `.approve`-family functions, list users/invitations, create
invitation (SHA-256 token hash stored, plaintext returned once), revoke,
accept (two-step RLS; COALESCE so an existing password is never overwritten),
replace grants (last active admin cannot be demoted or deactivated) and
set status (self-deactivation banned). Routes (`/users`, `/invitations`,
`/invitations/{id}/revoke`, public `/invitations/accept` with origin check and
rate limit, `/users/{id}/grants`, `/users/{id}`, `/functions`) are all gated by
`require_permission("users.manage", product="*", market="*")`.

Frontend: new `web/src/pages/Users.tsx` at `/settings/users` — directory table
(person, role, function chips, product/market scopes, MFA method, last sign-in,
status, edit/deactivate actions), invite form with a checkbox function picker,
one-time accept-token panel (reveal/hide; no e-mail sender exists so the token
is returned in the invite response for out-of-band delivery), pending-invitation
table with revoke, and an informational note that e-mail OTP is the only
sign-in path for invited users until self-service TOTP enrolment exists.
App.tsx wires the route, breadcrumb and a Settings-page link (only when
users.manage is granted). Small design tokens-only CSS for the function picker
grid and settings link.

Checks (UTF-8 env, RCI_TEST_DATABASE_URL to rci_test_foundation):
`uv run --no-sync pytest -q` → 65 passed, 0 failed, 0 skipped (one
Starlette/AnyIO deprecation warning), 30.73s; `uv run --no-sync ruff check
api/src api/tests api/alembic` → clean; `cd web && npm run build` (tsc -b +
Vite, strict TS) → passed; `alembic heads` → single head 0004 applied.
Migration downgrade for 0004 is a no-op per the 0003 precedent (additive-only
policy; tested `downgrade -1` + `upgrade head` round trip on 0003).

Known blockers / deliberate limits: no e-mail sender, so invited users can only
sign in via e-mail OTP once a sender exists; the accept token is displayed once
in the UI and cannot be retrieved again. `ws.user.status` is account-wide, not
per-workspace — deactivating a person blocks sign-in everywhere (per-workspace
membership deferred to WP-04). Browser/axe acceptance for the Users page, the
WP-04 workspace directory and real workspace names in the frontend remain
pending. No commits were made in this session.


## 2026-10-20 - WP-04 workspace settings and store directory (F-A03 / F-A04 / REQ-003 / REQ-004)

First WP-04 slice: workspace configuration plus the store directory, with the
SCR-101 account settings screen.

Migration 0005_workspace_settings (applied to rci_local; additive only): adds
ws.workspace.timezone (default 'Asia/Kolkata', editable - the India-first R0
default, not a hard-coded marketplace fact) and ws.workspace.period_start_day
(CHECK 1..31); creates ws.store (name unique per workspace, channel enum exactly
per rule 13, market, currency CHAR(3) uppercase CHECK, timezone,
period_start_day, active flag, revision, workspace RLS, SELECT/INSERT/UPDATE
grants only - no DELETE, stores archive via active=false).

API (workspace/api/settings.py): GET /workspace/settings for any member; PATCH
gated by users.manage with optimistic revision (409 REVISION_CONFLICT), 400
NO_CHANGES, IANA timezone validation via zoneinfo, ISO currency pattern,
strip/control-character name check, audit action workspace.settings_updated.
GET /stores for any member; POST /stores and PATCH /stores/{id} gated by
users.manage (409 STORE_EXISTS on duplicate name, 404 outside the workspace,
audit store.created / store.updated, market upper-cased, demo workspaces
blocked by require_permission DEMO_READ_ONLY).

Frontend: new web/src/pages/AccountSettings.tsx at /settings/account (SCR-101) -
workspace defaults form (name, reporting currency, FX policy, default timezone
with browser IANA datalist, period start day; the form remounts on revision so
a 409 reload shows server truth), store directory table with edit/archive/
reactivate, add/edit store form (channel select from the rule-13 enum). App.tsx
wires route, breadcrumb, nav highlighting and Settings-page links; tokens-only
CSS for forms inside settings panels.

Local seed: initialize_shopify_workspace.py now ensures connectors.manage,
profit.read and users.manage (ON CONFLICT DO NOTHING); ran it so the existing
local integration workspace can write settings and stores.

Checks (UTF-8, RCI_TEST_DATABASE_URL to rci_test_foundation):
- uv run --no-sync pytest -q: 70 passed, 0 failed, 0 skipped (one Starlette/
  AnyIO deprecation warning), ~21s. Includes 5 new REQ-marked tests: REQ-004
  settings read/update/conflict/validation/guards, REQ-003 store lifecycle,
  isolation and demo read.
- uv run --no-sync ruff check api/src api/tests api/alembic scripts: clean.
- cd web && npm run build (tsc -b + Vite, strict TS): passed, JS 216.9 kB raw
  / 64.7 kB gzip.
- uv run alembic heads: single head 0005_workspace_settings; downgrade -1 then
  upgrade head round trip passed; column and constraint verified in the live DB.
- python engineering/check_register.py: exit 0 (existing CALC-046 note only).
- python engineering/reference_calcs.py: 155/155 PASS.

NOT RUN: web npm run lint (script does not exist yet), mypy (not installed in
this environment), browser/axe acceptance for the Account settings page.

Deliberate limits: legal entities, brands and warehouses (rest of F-A03) are not
built - stores only; workspace timezone and period are defaults that the profit
core consumes from WP-07; GET /workspace/settings is membership-level because
workspace name and timezone are not secret inside the workspace. Two test bugs
were found and fixed during the slice: the duplicate-name catch used a psycopg
diag attribute that asyncpg does not have (now a constraint-name substring
check), and a test helper passed a headers dict where a session dict was
expected. No commits were made in this session.


## 2026-10-20 - WP-04 legal entity and brand directory (F-A03 remainder / REQ-003 / REQ-004)

Migration 0006_entity_directory (applied to rci_local and rci_test_foundation,
single head, downgrade -1 + upgrade head round trip passed): ws.legal_entity
(name, country, active, unique (workspace_id, name), RLS, no DELETE), ws.brand
(name, active, same pattern), ws.store gains optional legal_entity_id and
brand_id foreign keys (additive; no FK from store to workspace consumers yet),
ws.workspace gains fiscal_year_start_month SMALLINT 1..12 default 1 with a
check constraint.

API (api/src/app/workspace/api/settings.py): GET/POST /legal-entities and
GET/POST/PATCH /brands - members read, users.manage write, extra=forbid bodies,
name cleanup, country uppercased like market, ENTITY_EXISTS/BRAND_EXISTS on the
unique name, REVISION_CONFLICT on stale If-Match style revision, 400
NO_CHANGES, audit legal_entity.created/updated and brand.created/updated.
PATCH /workspace/settings accepts fiscal_year_start_month (validated 1..12).
POST/PATCH /stores accept legal_entity_id/brand_id and verify the referenced id
belongs to the workspace under RLS (404 NOT_FOUND when absent); the link can be
replaced but not yet cleared (explicit null is ignored - ceiling noted).

Tests (api/tests/platform/test_workspace_settings.py): new REQ-003 test covers
entity/brand create, duplicates, listing, archive via patch, store linking,
orphan reference 404, peer write 404 and audit counts; REQ-004 tests now assert
fiscal_year_start_month round trip and reject 13. Module: 6 tests.

Frontend (web/src/pages/AccountSettings.tsx): shared entrySection renders the
Legal entities and Brands panels (add/edit/archive/reactivate, country field
only for entities); Workspace defaults form gains fiscal year start month;
store form gains Legal entity and Brand selects fed from the directories;
store table shows both columns; page heading updated to "Entities, currency and
stores".

Checks (UTF-8, RCI_TEST_DATABASE_URL to rci_test_foundation):
- uv run --no-sync pytest -q: 71 passed, 0 failed, 0 skipped (one Starlette/
  AnyIO deprecation warning), ~23s.
- uv run --no-sync ruff check api/src api/tests api/alembic scripts: clean.
- cd web && npm run build (tsc -b + Vite, strict TS): passed, JS 222.8 kB raw
  / 65.9 kB gzip.
- uv run alembic heads: single head 0006_entity_directory.
- python engineering/check_register.py: exit 0 (existing CALC-046 note only).
- python engineering/reference_calcs.py: 155/155 PASS.

NOT RUN: web npm run lint (script does not exist yet), mypy (not installed in
this environment), browser/axe acceptance for /settings/account.

Deliberate limits: warehouses stay for the inventory slice (WP-15+); no
per-workspace membership model yet (deferred); store legal/brand links cannot
be cleared through PATCH (null is ignored); GST/TCS/calculation-logic tabs of
SCR-101 wait for the tax and profit-core slices (tax settings remain UNVERIFIED
until CA sign-off). No commits were made in this session.

## 2026-12-14 — replica plan and mockup reference capture (M0)

User requested a complete replica of the RAMA product workbench mockup.
first for IN/UK/US/EU. Read the signed-in mockup through Chrome's built-in remote
debugging (user enabled chrome://inspect remote debugging; agent attached over the
DevTools WebSocket, navigation clicks only, no form submissions).
- docs/knowledge-bank/REPLICA_PLAN.md: approved plan (context, stack, HLD, LLD,
  milestones M0..M10, verification).
- docs/ux/mockup/: 66 reference pages (65 screens + index) with desktop 1440 and
  mobile 390x844 screenshots (145 JPEGs, ~19 MB); staff e-mails masked as
  user@example.test in text and pixels; screens outside the register named MOCK-nnn.
  Capture used the mockup's "All" data mode (synthetic INR data only).
- docs/ux/mockup_gap_matrix.md: 70 in-scope screens -> mockup capture, owning WP,
  milestone, repo status (59 captured; SCR-010/011/016 are inside the overview).
- docs/governance/CC-001_mockup_extra_screens.md: draft change request (BLOCKER) for
  MOCK-138 manual Amazon/Walmart uploads, MOCK-139 shared storage, M14 workbench.
Capture/matrix tools kept out of the repo in .tmp/mockup-capture/.
No application code, migrations or register/vector changes. No commits.

## 2026-12-14 — pre-commit hooks, CI, branch rules, connector unit tests

User asked for pre-commit, branch rules, CI and unit tests.
- pre-commit 4.7.0 added to the uv dev group; .pre-commit-config.yaml (commit: no commit
  to main, merge markers, YAML, >1 MB files, private keys, ruff, check_register,
  reference_calcs, web typecheck; push: pytest, vitest). Hooks installed locally.
- .github/workflows/ci.yml: jobs `api` (PG16 + Redis 7 services, pre-commit gates,
  migration round trip + single head, pytest incl. DB tests, coverage >= 80 %) and
  `web` (npm ci, vitest, build). Read-only permissions, no secrets, no deploy.
- .github/rulesets/main.json + docs/runbooks/ci-and-branch-rules.md: PR required,
  `api`/`web` checks required and up to date, no force push/deletion. NOT APPLIED:
  gh is not logged in on this machine; a repository admin must apply it.
- api/tests/ingestion/test_shopify_connector.py: 54 network-free REQ-123 tests for the
  CON-05 client (revocation 401/403, 429 retry-after bounds, GraphQL throttling,
  version/size guards, read-only scope probe), devfile credential binding and the
  raw-write PII allow-list / 4-dp money normalization, pagination.
- Bug fixed: persistent GraphQL THROTTLED after the last retry returned 502
  SHOPIFY_QUERY_FAILED; now 429 SHOPIFY_THROTTLED (retryable).
Checks (CI simulation with throwaway PG16/Redis7 containers on 55432/56379, removed after):
alembic upgrade/downgrade/upgrade ok, heads 1; pytest 125 passed, coverage 85.94 %;
ruff clean; pre-commit all hooks passed (commit and push stages); web vitest 25 passed,
build ok. CI itself has not run on GitHub yet (branch not pushed).

## 2026-12-14 — replica M1: app shell parity (WP-02 remainder, WP-32/WP-33 shell)

- web/src/shell/: nav.ts (mockup nav groups, related-screen tab bars, module/release
  tags, ROUTES matcher with params and aliases), filters.ts (URL-query report filter),
  Shell.tsx (sidebar, top-bar entity/reporting-data filters, Ctrl-K search, breadcrumb +
  release chip, title, related tabs, store/period/currency row on reporting screens,
  data-quality bar on every screen, screen-contract drawer), CommandPalette.tsx.
- scripts/generate_web_register.py -> web/src/screenContracts.generated.ts (features,
  conditional, MUST REQs, in-scope CALCs, WPs, releases per in-scope screen).
- App.tsx routes all 70 screens through the shell (built pages: SCR-120/010 dashboard,
  SCR-100, SCR-101, SCR-115; others render the Stub). /settings became pages/MyAccess.
  Dashboard reads the shared filter; page h1s moved to the shell.
- Tokens: nav-active-bg/-text and table-head in dark, light and rama sets; shell CSS
  incl. 900 px rail and 390 px layouts.
- Tests: shell.test.tsx (13): nav/tab screens in scope, route round trip for every
  routable screen, params/aliases, search, contracts == independent register
  recomputation, URL filter round trip, rendering, axe in light and dark.
Checks: web vitest 38 passed (7 files); npm run build ok (JS 293.9 kB / 89.5 kB gzip);
check_register exit 0; reference_calcs 155/155; ruff clean. Visual check in the
built-in browser (preview mode, API not running) at 1440x900 and 390x844 against
docs/ux/mockup: shell layout matches; mobile tab/sidebar/quality-bar overlaps fixed.
NOT RUN: Playwright e2e (not installed), signed-in run against the API.

## 2026-12-14 — replica M2: ledger core and synthetic 4-store demo (WP-06/WP-07/WP-37 slice)

- Migration 0007_ledger_core (spec §3.2/§3.13): ws.channel (7 seeded), ws.currency_rate
  (+ optional workspace_id for manual rates; shared rows readable, workspace rows
  writable), cost.product / product_variant / sku_map / cost_batch, ledger.revision,
  order_header, order_line, refund_event, fee_taxonomy, fee_event (partitioned),
  ads.ad_account, ads.ad_spend_day (partitioned). RLS on every business table; no
  DELETE grants; append-only triggers on revision, fee_event, refund_event.
- app/ledger/domain/facts.py: Order/OrderLine/Refund/Fee/SpendDay with Decimal-only,
  <=4 dp, ISO currency, aware-time validation; lossless canonical body (money as
  strings) doubling as the synthetic normalizer.
- app/ledger/service/writer.py: raw-first idempotent append (ing.raw_receipt), order
  upsert with revision/supersedes on change, append-only refunds and fees, unknown fee
  codes registered 'unclassified' and kept in totals, SKU resolution via sku_map (never
  guessed), API spend supersedes CSV spend per account x day.
- app/ledger/service/demo_seed.py + scripts/seed_demo_ledger.py: deterministic per
  store-day generator for IN (INR) / UK (GBP) / US (USD) / EU (EUR) Shopify stores under
  four SYNTH legal entities, disconnected synthetic connectors, products, INR COGS
  batches (candle COGS starts late -> cogs_missing), repeat customers, refunds, gateway
  fees, monthly unknown fee, Meta spend CSV estimates, monthly manual FX to INR.
- Tests: test_ledger_facts.py (17) and test_ledger_writer_db.py (9): seed, invariant
  ingest idempotent, raw+revision lineage (REQ-175), unclassified fees in totals
  (REQ-164), cogs coverage, restatement revision, API-over-CSV spend (REQ-117),
  append-only, RLS isolation.
Checks (throwaway PG16/Redis7 on 55432/56379, removed): alembic upgrade/downgrade/upgrade
ok, single head 0007_ledger_core; pytest 151 passed, coverage 88.56 % (ledger 95-100 %);
pre-commit all hooks passed incl. ruff, check_register, reference_calcs 155/155, web
typecheck; pre-push pytest + vitest passed.
NOT RUN: scripts/seed_demo_ledger.py against the local rci_local DB (local Postgres
container not running; port 5432 is used by another project).

## 2026-12-14 — replica M3: profit engine and reporting API (WP-07/WP-08/WP-32/WP-34 slice)

- Migration 0008_store_tax_basis: ws.store.tax_basis (inclusive/exclusive, spec
  ws.marketplace.tax_basis); demo US store exclusive.
- app/profit/domain/calcs.py: CALC-001/002/003/004/005/010/011/012/013/014/015/016/017/
  023/026/030/045/050/051/053/054/059/079/108 as exact Decimal functions (null on zero
  or unknown denominators, null propagation, conserving allocation).
- app/profit/domain/pnl.py: Components; Shopify compat stack (Sales, Advertising,
  Payment fees, Unclassified fees, Other fees, COGS, Tax) and CM regrouping; compat NP ==
  CM NP enforced (PL_MODE_MISMATCH otherwise); metrics incl. NP margin (net basis), ROI,
  ROAS, POAS, MER (D2C), TACOS, AOV, % refunds. Shipping/pick-pack (WP-35) and expenses
  (WP-10) lines are not shown until those exist (never zero).
- app/profit/repo/read.py + service/report.py: on-read aggregates per store-local day and
  variant (period-method COGS by order date), refunds, fees by taxonomy line, ad spend,
  order counts; FX via workspace manual rates (direct / inverse / one pivot) with rate-id
  lineage, FX_MISSING -> null money; tiles (today/yesterday/MTD/forecast/last month,
  CALC-108 vs prior same elapsed days), P&L by day/month, product/store/entity/channel
  rows with store-level fees and spend allocated by Sales share + Unallocated row.
- app/profit/api/routes.py: GET /api/v1/profit/summary|tiles|pnl|products (entity,
  channel, store, period keys resolved server-side, custom from/to, currency, grain,
  basis, group_by). Stores filtered by profit.read market scope (market:<m> /
  country:<c> / *); product-scoped grants see nothing until product filtering exists.
- api/tests/golden/test_vectors.py: 139 in-scope vectors through app code — 38 pass,
  101 xfail(strict) naming their WPs; plus profit domain invariants (compat == CM,
  null propagation, ratio of sums, allocation conservation, FX paths/round trip,
  periods) and 9 PostgreSQL API tests (REQ-079).
Checks (throwaway PG16/Redis7, removed): alembic round trip ok, head 0008_store_tax_basis;
pytest 216 passed + 101 xfailed, coverage 90.42 % (profit 96-100 %, ledger 95-100 %);
ruff clean; pre-commit hooks passed (check_register, reference_calcs 155/155).

## 2026-12-14 — replica M4: profit screens on the profit API (WP-08 / WP-32 / WP-34 UI)

- web/src/profitApi.ts: wire types, profitPath (shared URL filter -> query) and
  useApiGet (abort on change, 401 -> session expiry).
- pages/profit/Overview.tsx (SCR-120/010/011/016/090): KPI strip with detail drawer
  (period, currency, flags, stores, FX rates used, data as of), five period tiles with
  CALC-108 comparison, "More · P&L" popover and View period, product table (group by
  SKU/store/entity/channel, search, column picker, pagination, CSV of API strings).
- pages/profit/PnL.tsx (SCR-013): Compat mode / Contribution view, month or day
  columns, row heatmap (value always shown as text), totals; Chart.tsx (SCR-012): SVG
  sales bars + net-profit line (gaps for nulls) with a value table; chart registered in
  ASSETS.md and the IP-scan allow-list. Old pages/Dashboard.tsx removed.
- Money: INR lakh/crore grouping. Profit domain: mode identity compared at 4 dp.
- Tests: profit.test.tsx (7: formatting, query building, overview rendering incl.
  missing COGS dash + flag, axe light/dark with data, preview makes no calls, P&L basis
  switch, chart gap); domain regression test for the FX precision mismatch.
Checks: web vitest 45 passed, build ok (JS ~311 kB); backend pytest 217 passed + 101
xfailed, coverage 90.44 %; ruff clean. Browser check (throwaway PG16/Redis7 rci_local,
365-day seed, synthetic local user, password-only local login; all removed after):
consolidated INR overview, GBP P&L across 13 months, chart, product table at 1440x900
and 390x844 — found and fixed the false PL_MODE_MISMATCH, toolbar wrapping, minus-sign
wrapping and a stale quality-bar note.
Deferred to a follow-up slice: Regions map (SCR-014, needs ship-region endpoint + geo
data), Trends (SCR-015), Order items (SCR-017), XLSX export (openpyxl), P&L compare/YoY,
"Choose tile metrics".

## 2026-12-14 — replica M5a: products & COGS batches, fee mapping (WP-09 / WP-07)

- Migration 0009_fee_taxonomy_revision: ledger.fee_taxonomy.revision + allowed P&L
  lines (payment_fee, marketplace_fee, shipping, refund_admin, tax_withheld, other,
  unclassified).
- app/costing/api/routes.py: GET /products (current unit COGS, batches, units sold,
  units without COGS, coverage present/partial/missing), GET/POST
  /variants/{id}/cost-batches, PATCH/DELETE /cost-batches/{id} (body/query revision,
  409 REVISION_CONFLICT, 409 BATCH_EXISTS, soft delete), GET /fee-taxonomy (events,
  totals per currency, workspace timezone), PATCH /fee-taxonomy/{id}. costing.read /
  costing.write; CSRF, demo read-only and audit on every write.
- Web: costsApi.ts; pages/costs/Products.tsx (SCR-020), CogsBatches.tsx (SCR-021:
  add / edit with revision / two-step soft delete, product picker for /products/all/cogs,
  read-only mode), FeeMapping.tsx (SCR-032, last posted via <When> in workspace tz).
- Demo seeder: no future-dated cost batches; optional not_after cutoff (CLI uses now)
  so no synthetic events lie in the future.
- Tests: test_costing_api.py (10, REQ-021/REQ-030: coverage, earlier batch completes
  July profit with sales unchanged, revisions, unique dates, soft delete + audit,
  invalid amounts incl. JSON number, reader/demo/CSRF refused, reclassification keeps
  net profit identical); costs.test.tsx (6 incl. axe); seed cutoff test.
Checks: backend 228 passed + 101 xfailed, coverage 90.67 % (costing API 94 %); alembic
round trip ok, head 0009_fee_taxonomy_revision; ruff clean; web 51 passed, build ok.
Browser check on a seeded non-demo local stack (all removed after): products coverage,
UI batch add (stored 555.2500 INR, candle units without COGS 227 -> 0), fee
reclassification in the UI (UNCLASSIFIED_FEE cleared, net profit unchanged to 4 dp);
found and fixed UTC-sliced dates on fee mapping and seeded future events.
Deferred to M5b: expenses (indirect/variable, schedules, CALC-011/024), shipping /
pick-pack profiles, payment-fee rules (CALC-022), order inclusion rules, landed cost,
import/export, bundles, recurring feeds, closed-period guard.

## 2026-12-14 — replica M5b: expenses in the P&L (WP-10; F-D07 / F-D08, REQ-036 / REQ-037)

- Migration 0010_expenses: cost.expense (indirect: amount/currency/frequency one_time,
  daily, weekly, monthly, monthly_amortized; variable: basis pct_of_sales, per_order,
  per_unit, pct_ad_spend with rate fraction or amount, show_under_advertising), store or
  workspace-wide, validity dates, revision, soft delete, RLS, integrity CHECKs.
- Domain: calcs.amortize (GV-026), recognized_on (CALC-024), variable_expense (CALC-091,
  GV-131); Components gain indirect/variable/ad-flagged expenses; compat adds the signed
  Expenses line (NP = GP + Expenses, CALC-051), advertising = spend + flagged expenses
  (CALC-079); CM deducts variable before ads and indirect after (CALC-011/013); the
  compat == CM identity holds (random invariant extended).
- Engine: expense cells per store-day; workspace-wide indirect expenses allocated to
  all active stores by daily sales share (equal on no-sales days, CALC-023 exact), so
  store views sum back to the consolidated figure; product rows allocate them too.
- API: GET/POST /expenses, PATCH/DELETE /expenses/{id} (revision, 422 on invalid
  combinations, audit, costing.read/write). Profit metrics add "expenses".
- Web: pages/costs/Expenses.tsx (SCR-030 indirect / SCR-031 variable; % input sent as
  a fraction via decimal.js); P&L labels; tile popover shows expenses.
- Tests: 10 PostgreSQL expense tests (amortized 3100/31x10 = 1000.0000 exactly and per-
  store parts sum back, store-scoped, 2 % of sales, ad-flagged 10 % of spend, compat ==
  CM, validation, revisions); domain recognition table + expense lines; GV-026 and
  GV-131 adapters (40 vectors through app code); 2 web tests incl. axe.
Checks: backend 252 passed + 99 xfailed, coverage 90.92 %; head 0010_expenses, round trip
ok; ruff clean; web 53 passed. Browser check (seeded non-demo stack, removed): UI-created
₹31,000 monthly-spread rent -> MTD expenses ₹14,000.0000, net profit down exactly 14,000,
four store shares summing to 14,000.0000; UI 2 % rule -> expenses = 14,000 + 2 % of sales
exactly; P&L compat shows the Expenses line.
Next (M5c): shipping / pick-pack profiles, payment-fee rules (CALC-020/021/022), order
inclusion rules (CALC-090); then expense conditions (SKU/tag) and closed periods.

## 2026-12-14 — replica M5c: shipping, pick & pack and payment-fee profiles (WP-13 / WP-35; REQ-033 / REQ-034 / REQ-035)

- Migration 0011_fulfilment_fee_profiles: ws.store.shipping_policy (sum | highest);
  cost.fulfilment_profile (shipping per unit, store and optional product; pick & pack per
  order + per item + optional first-X rate; dates, revision, soft delete, CHECKs, RLS);
  cost.payment_fee_rule (store, payment any | prepaid | cod, mode rule | auto, platform and
  gateway fractions, fixed fee + currency, dates, revision, soft delete, RLS).
- Domain: calcs.mixed_order_shipping, pick_pack, payment_fee_estimate, actual_or_estimate,
  effective_profile (product profile beats general, latest start wins); compat lines
  Shipping costs and Pick & pack after Advertising; CM includes them; flags
  SHIPPING_COST_MISSING / PICK_PACK_MISSING (null, never zero, status incomplete),
  FULFILMENT_ESTIMATE, PAYMENT_FEE_ESTIMATE, PAYMENT_FEE_PENDING. Golden adapters GV-020,
  021, 022, 023, 024, 117, 136, 137.
- Engine: per-order estimate cells (report.add_fulfilment); a payment rule applies only to
  orders without an actual payment fee (CALC-105); product rows allocate the new lines.
  The P&L omits the Shipping / Pick & pack rows until a profile of that kind exists.
- API: GET/POST /fulfilment-profiles, PATCH/DELETE /fulfilment-profiles/{id}, GET/POST
  /payment-fee-rules, PATCH/DELETE /payment-fee-rules/{id}, PATCH
  /stores/{id}/shipping-policy (revision 409, 422 validation, 404 foreign refs, audit).
- Web: pages/costs/Fulfilment.tsx (SCR-033 profiles + mixed-order policy, SCR-135 payment
  fees, % sent as fractions); P&L and flag labels.
- Tests: 6 PostgreSQL API tests; 3 web tests incl. axe.
Checks: backend 266 passed + 91 xfailed, coverage 91 % (costing api 94 %, profit 93-100 %);
head 0011_fulfilment_fee_profiles, upgrade/downgrade/upgrade exit 0; ruff clean;
check_register ok; reference_calcs 155/155; web 56 passed, build ok. Browser check (seeded
non-demo stack, removed): UI ₹50/unit profile -> MTD Shipping costs -7,100.0000 and net
profit down exactly 7,100; all stores switched to Highest -> -5,750.0000; UI payment rule
left payment fees unchanged (actuals present); compat NP == CM NP (213,050.9410).
Not covered: the payment-estimate path end to end (demo orders all carry actual fees; the
calc is covered by golden vectors); profile editing in the UI (dated profiles replace it).

## 2026-12-14 — replica M5d: order inclusion rules, RTO handling, return costs (WP-35; REQ-090 / REQ-091)

- Migration 0012_order_rules_returns: ledger.order_header.tags; cost.order_inclusion_rule
  (store or all, rule_type status | channel | tag, value, retain_costs default true,
  treat_as_rto which forces retain_costs; unique live rule per store/type/value);
  cost.return_cost_profile (return shipping per item, processing per package and per
  item, dated, revisioned, soft delete) and cost.return_surcharge (country, amount +
  currency, set at creation). RLS and grants (no DELETE).
- Ledger: Order facts carry tags through raw (tuple serialization now handles plain
  values); the synthetic seed tags some India COD orders RTO / COD_CANCELLED from a
  separate generator, so every other synthetic figure is unchanged.
- Domain: calcs.matching_rules (CALC-090), return_costs (CALC-077), rto_cost (CALC-104);
  Components.return_costs with compat/CM "Return costs" line and RETURN_COST_MISSING
  (null, status incomplete). Golden adapters GV-101, GV-118, GV-130 (56 vectors through
  app code).
- Engine: rules are evaluated in SQL at projection (read.EXCLUDED / COSTS_DROPPED / RTO):
  excluded orders leave sales, tax, COGS, refunds, order counts and allocation weights;
  their fees and per-order estimates stay unless no matching rule retains costs. Return
  costs per returned order and posted day; RTO orders add the return shipping leg.
- API: GET/POST /order-inclusion-rules (observed statuses, channels and tags for
  suggestions; 409 RULE_EXISTS), PATCH/DELETE /order-inclusion-rules/{id}; GET/POST
  /return-cost-profiles, PATCH/DELETE /return-cost-profiles/{id} (revision, audit).
- Web: OrderRules screen (SCR-136) with suggestions from observed values and a kept-costs
  toggle; return cost section on SCR-033 ("DE 150, FR 90" surcharges); labels and flags.
- Tests: 4 PostgreSQL API tests checked against independent ledger counts; 2 web tests
  incl. axe; M5c tests adapted to the second form on SCR-033.
Checks: backend 273 passed + 88 xfailed, coverage 91 % (costing api 94 %, profit 94-100 %);
an earlier full run stalled for 3.6 h (machine asleep) and 6 fixture logins failed; the
modules passed alone and the clean rerun passed. Head 0012_order_rules_returns,
upgrade/downgrade/upgrade exit 0; ruff clean; check_register ok; reference_calcs 155/155;
web 58 passed, build ok. Browser check (seeded non-demo stack, removed; India, 1 Sep -
14 Dec): UI COD_CANCELLED tag rule -> orders 189 -> 188, payment fees unchanged; UI RTO
rule -> 185 orders; UI ₹70/item return profile -> Return costs -1,120.0000 = 70 x (10
returned items + 6 RTO units, both counted in the ledger); compat NP == CM NP; consolidated
view flags RETURN_COST_MISSING for stores without a profile.
Not built: rechannel_b2b draft-order action (needs WP-31 B2B), courier actuals (M5e).

## 2026-12-14 — replica M5e: courier / 3PL actual charges (WP-35; F-D16 CONDITIONAL, REQ-092 / REQ-183)

- Migration 0013_courier_actuals: ing.courier_file (raw record of each upload, allow-listed
  columns only, sha256-unique), ing.courier_invoice (footing: balanced | unbalanced |
  no_header_total), ing.courier_charge (spec §3.8 columns, line-hash dedup, match status /
  method / order, revision), ledger.fulfilment_tracking (AWB per order). RLS; no DELETE.
  Deviation: no connector_id (ing.connector CHECK admits only CON-05; see BLOCKERS).
- Settings flag RCI_COURIER_ACTUALS (default false): routes answer 404 while off; the UI
  shows a short note instead of the import form. Function code logistics.write added (spec
  §RBAC v0.2) for imports and manual matches.
- Parser (ingestion/connectors/courier/parse.py): canonical CON-32 columns only, consignee
  and any other columns dropped at parse, Decimal amounts, row errors name the line,
  10 MB / 50k-row limits, footing ± 1.00, match rules (AWB, reference, both, ambiguous).
- Service: one upload per store; invoices upserted, lines deduplicated, footing recomputed;
  matching retries every open row of the store on each import; rows matched by reference
  teach their AWB to fulfilment_tracking so AWB-only re-bills match later.
- Engine: matched charges on balanced (or header-less) invoices replace the shipping
  estimate of their order (forward + COD + other) and its return estimate (return + RTO),
  booked on the order day (CALC-105, GV-117); a courier RTO status or charge excludes the
  sale and keeps the costs (CALC-104); unmatched cost stays in totals on the upload store's
  invoice day (COURIER_UNMATCHED); held invoices raise COURIER_INVOICE_UNBALANCED. With no
  profile of a kind, orders without a charge are not modelled and COURIER_PARTIAL says so
  (found in the browser check: the stricter rule nulled net profit for any partial file).
- API: POST /courier/imports (JSON text upload), GET /courier/charges (?match_status, open
  queue, held invoices), PATCH /courier/charges/{id} (match by order reference, dispute,
  ignore, reopen; revision 409), GET /courier/status. All audited.
- Web: pages/costs/Courier.tsx on SCR-033 (import form, result summary, held invoices,
  unmatched queue with match / ignore); flag labels.
- Tests: 4 parser tests; 4 PostgreSQL API tests (GV-117 delta on seeded orders, courier
  RTO, AWB learning, manual match, footing hold, duplicate file 409, PII not stored, flag
  off 404, partial without profiles); 2 web tests incl. axe.
Checks: backend 281 passed + 88 xfailed, coverage 91 %; head 0013_courier_actuals,
upgrade/downgrade/upgrade exit 0; ruff clean; check_register ok; reference_calcs 155/155;
web 60 passed, build ok; scan_cassettes.py NOT RUN (script does not exist yet). Browser
check (seeded non-demo stack, flag on, removed; India 1-14 Dec, ₹80/unit profile):
UI CSV import -> 2 matched + 1 unmatched, consignee column dropped; shipping -3,440 ->
-3,460.0000 exactly as computed (actual 300 vs 4 x 80, RTO 65 vs 80, unmatched 55);
orders 21 -> 20 (courier RTO); return costs -65.0000; UI manual match cleared the queue and
COURIER_UNMATCHED with shipping unchanged.

## 2026-12-15 — replica M4b: Regions, Trends, Order items, compare, XLSX (WP-08 / WP-32; REQ-013 / 014 / 015 / 016 / 118)

- Engine: one `grain` switch (variant | region | order) on the line, refund, fee and
  order-count reads; cells carry a `detail` key, and fulfilment / return / courier cells
  get the order's region or id. `products()` groups by region or order with the same
  sales-share allocation of store-level costs, so regions and orders sum back to the P&L.
  CALC-111 region key = ship_country-ship_region, country only, or UNKNOWN (never inferred
  from store, currency or entity); calcs.by_region + GV-149 adapter (57 vectors via app).
- API: GET /profit/regions, /profit/order-items (q on order ref / SKU, region, sort,
  offset / limit, local placed_at with offset), /profit/trends (metric, months, all row,
  CALC-045 forecast for the current month, compare previous | yoy, ratios in points);
  /profit/pnl gains compare (compare, delta, delta_pct per line); report.compare_range.
- Web: pages/profit/Regions.tsx (equal-tile cartogram for IN / US / GB / EU from geo.ts,
  hatched = unavailable, coral = negative, outlined = no records; table with orders per
  region), Trends.tsx (sparklines, heatmap, sort, forecast est., compare), OrderItems.tsx;
  P&L compare columns; XLSX export written in the browser (web/src/xlsx.ts: stored zip +
  CRC-32, exact numeric cells from 4-dp strings, no dependency) on products, regions,
  trends and order items. Sparkline allow-listed in the IP test and ASSETS.md.
- Seed: EU orders now carry the country only (the region draw stays, so other synthetic
  figures are unchanged).
- Tests: 4 PostgreSQL API tests (regions and orders reconcile to the total, distinct
  orders per region, search / paging / sort, trends months and previous-period compare,
  P&L compare); 4 page tests incl. axe; 3 XLSX writer tests.
Checks: backend 286 passed + 87 xfailed, coverage 91 % (profit 93-100 %); head unchanged
0013_courier_actuals (no migration); ruff clean; check_register ok; reference_calcs
155/155; web 67 passed, build ok. Browser check (seeded non-demo stack, removed): India map
filled for states with orders; MTD regions sum to sales 699,687.3110 and net profit
221,672.9810 exactly; EU rows country-only; trends over 13 months with the December
forecast 699,687.311 x 31 / 15 = 1,446,020.4427; order items newest first in store time;
XLSX download is a valid workbook (PK header, sheet rows). Fixed during the check: default
map order and tile size; region "View orders" accessible name.
Not built: Order-detail drawer, saved views, server-side exports of all pages (the browser
exports the loaded page / table).

## 2026-12-15 — replica M6a: customer economics (WP-14; REQ-052, 053, 055, 100, 101, 171, 172)

- M6 split: M6a customers (this), M6b inventory (WP-15), M6c exceptions & Money Back
  (WP-16 / WP-17).
- Migration 0014_customer_replenishment: schema cust; cust.replenishment_cycle (product,
  cycle_days, grace_days, revision, soft delete, RLS). Everything else is computed on read.
- Domain app/customers/domain/ltv.py: buyer = (market, hashed customer id) (GV-036),
  CALC-033 maturity (GV-035), CALC-035 repeat label never "subscription" without a contract
  source (GV-037), CALC-034 CAC (GV-061), CALC-036 payback incl. ZERO_CAC (GV-062/065/071),
  CALC-106 due date and repurchase rate (GV-119), CALC-084 window set (GV-124), cohorts.
  66 golden vectors now run through app code (harness: repurchase_rate compared at 4 dp).
- Service: order facts from the profit engine at order grain (net sales ex tax,
  contribution before ads, net profit incl. allocations; per-line profit by sales share),
  so customer figures reconcile with Order items / the P&L; report.context() moved from the
  profit routes into the profit service for reuse.
- API /customers: ltv (window current | 3..48 months, product windows 3/6/12/24 or
  12/24/36/48, pseudonymous buyers, history-incomplete flag, unknown-buyer count), cohorts
  (retention | cumulative sales | contribution per buyer, IMMATURE months), repeat (by
  brand; subscriptions label REPEAT_ORDERS), replenishment (due list sorted by closeness to
  today, repurchase rate), replenishment-cycles CRUD (costing.write, revision, audit).
- Web: pages/customers/Customers.tsx (SCR-050 / 051 / 052 / 132) with CSV / XLSX exports.
- Tests: 4 PostgreSQL API tests checked against independent SQL counts (customers, new
  customers, repurchase rate, cohort sizes, repeat buyers, due-list size) and Order items
  (LTV net sales per order date); 4 page tests incl. axe.
Checks: backend 299 passed + 78 xfailed, coverage 92 % (customers 97-100 %); head
0014_customer_replenishment, upgrade/downgrade/upgrade exit 0; ruff clean; check_register
ok; reference_calcs 155/155; web 71 passed, build ok. Browser check (seeded year of data,
removed): LTV MTD 67 customers / 7 new; ~350 ms per customers request over 12 months;
13 cohorts covering all 768 buyers, month-0 retention 100 %; UI-added 30-day carbon
cartridge cycle -> 573 purchases fallen due, 54 repurchased (9.4 %); the due list now opens
with buyers due today instead of long-lapsed ones (fixed during the check).
Not built: manual acquisition-spend overrides per cohort, subscription contracts (F-F04
CONDITIONAL, needs an app of record, DISC-13), contact actions (no PII is held).

## 2026-12-15 — replica M6b: inventory planner, purchase orders, reconciliation (WP-15; REQ-056..062, 086, 102, 103)

- Migration 0015_inventory: schema inv; warehouse, fulfilment_source (store -> warehouse),
  location_map (CALC-092 shared pools), stock_snapshot (daily count per warehouse and
  product), stock_movement (received / removed / signed adjust), supplier, product_setting
  (lead-time components, target, safety, growth, season, 5 velocity weights, MOQ, carton,
  pipeline basis), purchase_order + lines (shipped / received qty, cost_batch link). RLS.
- Domain app/inventory/domain/planner.py: CALC-037 weighted OOS-adjusted velocity, 038 days
  of cover, 039 reorder (ROUND_CEILING to carton / MOQ), 040 reconciliation, 062 days until
  next order (compat and pipeline basis), 063 stock value / potential, 064 funds needed and
  at risk, 065 missed profit, 086 landed cost, 089 profit forecast, 092 pooled units.
  14 golden vectors added (80 run through app code).
- Service: planner per warehouse x product (sales units from the ledger via fulfilment
  sources, price and profit per unit from the profit engine over 30 days, COGS from the
  latest batch with FX); reconciliation with ledger shipments; costing.service.batches
  creates landed-cost batches on PO close; report.fx_table() for other contexts.
- Demo seed app/inventory/service/demo.py (also run by scripts/seed_demo_ledger.py):
  4 warehouses, location map, a year of daily counts derived from the seeded sales,
  replenishment receipts, a late-reordered UK candle (stock-outs) and a 3-unit factory loss.
- API /inventory: planner, history (reconciliation + daily series), warehouses, product
  settings GET / PUT (revision), suppliers CRUD, purchase orders create / transitions /
  receive / close (inventory.write, workspace-local dates, audit), shipments.
- Web: pages/inventory/Inventory.tsx (SCR-060 / 061 / 062 / 063 / 064 / 137); send() allows
  PUT; PO buttons carry explicit accessible names.
- Tests: 6 PostgreSQL API tests (planner vs snapshots / pipeline / carton, reconciliation
  balanced except the seeded loss, full PO lifecycle -> 440 / 840 landed batches, inbound
  %, settings validation and revision, first-count regression); 4 page tests incl. axe.
Checks: backend 319 passed + 64 xfailed, coverage 92 % (inventory 89-100 %); head
0015_inventory, upgrade/downgrade/upgrade exit 0; ruff clean; check_register ok;
reference_calcs 155/155; web 75 passed, build ok. Browser check (seeded year, removed):
planner totals stock value 8,27,520, funds needed 16,15,600, 7 to reorder now; UI receive
of 40 + close on PO-SYNTH-002 -> 120/120 and a 200.0000 INR landed batch (180 + 2,400 / 120).
Bug found and fixed in the check: a period starting before any stock count used an
opening of 0 (every row showed the initial stock as shrinkage); now it starts from the
first count in the period (regression test added). After the fix 14 of 16 rows balance;
the factory loss (-3, seeded) and the UK candle receipt recorded today but not yet in the
3PL count (-40, timing) remain, as expected.
Not built: SCR-065 sourcing scan, F-G06 prep centre, F-G11 Walmart WFS (R2), stock age
(needs lots), real stock import (M9).

## 2026-12-15 — replica M6c: alerts engine and Money Back (WP-16 / WP-17; REQ-064..067, 069, 070, 104)

- Migration 0016_moneyback_alerts: schemas mb and alert; mb.reimbursement_candidate
  (stable source_key, counterparty, claimable, deadline, estimate + currency, status),
  mb.claim (case reference, policy version, evidence and appeal notes, deadline, status
  filed / appealed / partial / realized / rejected / withdrawn), mb.claim_credit (no
  UPDATE grant), alert.alert_rule (priority, params, dedup TTL, escalation, channels,
  recipients, exclusions), alert.alert (unique open dedup hash). RLS.
- Domain: moneyback/domain/claims.py CALC-044 realization, 068 gap, 069 fee overcharge,
  070 refund without return (45..105 days), 071 lost / damaged at COGS; alerts/domain/
  engine.py rule catalogue, CALC-043 dedup hash and TTL, escalation. 6 golden vectors added
  (86 through app code; harness compares `rate` at 4 dp).
- Money Back scan (POST /moneyback/scan): warehouse losses and damaged units over the
  60-day window from the inventory reconciliation (own factory = internal write-off,
  not claimable), refunds with the return still pending, courier lines billed above
  1.10 x declared weight. Upserts by source key; claimed / ignored candidates freeze;
  expired past deadline. Synthetic seed: a quarter of refunds now wait for the return
  (separate random stream). API: candidates by group, ignore, file claim (manual record),
  claims list with totals, status changes (appeal only after rejection), credits.
- Alerts (POST /alerts/run, GET /alerts, resolve, resolve-all, GET / PATCH /alert-rules):
  OOS_SOON, REORDER_DUE, SHIPMENT_DEVIATION, COGS_MISSING, UNCLASSIFIED_FEE,
  AD_SPEND_MISSING, AD_SPEND_SPIKE (spend only), SOURCE_STALE, COURIER_UNMATCHED; dedup
  within the rule TTL (also against recently resolved alerts); conditions that clear
  resolve automatically; exclusions per rule; e-mail recorded as not configured.
- Web: pages/exceptions/Exceptions.tsx (SCR-076 alerts with auto-run, SCR-077 routing,
  SCR-070 / 071 / 072 candidates with claim form, SCR-073 claims with credits / appeal).
- Tests: 4 PostgreSQL API tests (scan vs SQL window count and amounts, internal write-off,
  idempotent scan, claim lifecycle 40 % -> realized with appeal, ignore not reopened,
  alerts dedup / resolve / TTL / auto-clear via exclusion, rule validation; "today" pinned
  to the seed); 5 page tests incl. axe.
Checks: backend 329 passed + 58 xfailed, coverage 92 % (alerts / Money Back 89-100 %); head
0016_moneyback_alerts, upgrade/downgrade/upgrade exit 0; ruff clean; check_register ok;
reference_calcs 155/155; web 80 passed, build ok. Browser check (seeded year, removed):
opening Exceptions ran the checks (14 inventory alerts, 7 major); the returns scan found 1
refund without return, matching the database count for the 45..105-day window; UI claim
($20.33) and a $8.13 credit -> partial, 40.0 %, $12.20 open.
Bug found by the tests: the refund scan filtered with the database clock instead of the
scan day (fixed: local refund day between today-105 and today).
Not built: Amazon FBA candidates and fee changes (CON-01), evidence packs / files, e-mail
sender, scheduled runs (worker, M9), F-H11 low-inventory-level fee alert (FBA). Credits are
tracked on claims, not booked into the P&L.

## 2026-12-15 — replica M7: reports, schedules, cashflow, accounting export (WP-11 / WP-25; REQ-150..154)

- Migration 0017_reporting: schema rep; rep.report_schedule (daily / weekly / monthly at an
  hour in the workspace timezone, csv / xlsx / json / bundle, destination signed_link or
  email, link token stored as SHA-256 only with a 30-day expiry, soft delete), rep.export
  (content <= 20 MB, sha256, 30-day expiry), rep.cash_entry (opening / investment / loan /
  dividend / other in / out), rep.gl_account_map. RLS; a link_lookup SELECT policy lets the
  unauthenticated shared-link path resolve one schedule by token hash.
- Domain reporting/domain/finance.py: CALC-027 settlement bridge, cash step, CALC-073
  forecast (mean of the last 3 complete months); golden adapters for GV-034 and GV-098
  (88 vectors through app code).
- Services: files.py renders CSV (UTF-8 BOM), JSON, XLSX (stdlib zip, no new dependency)
  and a Claude-ready ZIP (data.csv, schema.json with conventions, README.md); catalogue.py
  10 reports built from the profit, customers, inventory and costing services;
  cashflow.py monthly cash (payouts estimated from CM net sales and channel fees until
  payouts are imported, operating costs, POs at order date, manual entries) and a
  balanced journal per month and store against a clearing account (tax credited to
  output tax payable; missing COGS / FX -> "Unavailable" row, never zero).
- API: GET /reports, GET /reports/{code}/export (streams; works read only), POST
  /reports/{code}/run, GET /exports, GET /exports/{id}, GET /exports/shared/{token} (no
  session, audited), /report-schedules CRUD + renew-link + run-due, GET /finance/cashflow,
  POST / DELETE /finance/cashflow/entries, GET / PUT /finance/accounts, GET
  /finance/accounting-export (CSV only). Permissions: profit.read, reports.schedule,
  costing.write. All writes audited with revision checks.
- Web: pages/reports/Reports.tsx (SCR-110 export + history, SCR-111 schedules with
  one-time link, SCR-112 cashflow + entries, SCR-113 journal + account mapping); the
  shared filter row now also shows on SCR-112 / SCR-113.
Checks: backend 336 passed + 56 xfailed, coverage 93 % (reporting 93-100 %); head
0017_reporting, upgrade/downgrade/upgrade exit 0, one head; ruff clean; check_register ok;
reference_calcs 155/155; web 86 passed (15 files), build ok. A first full backend run in
this session reported 4 errors that were not captured; the rerun was clean (not
reproduced). Browser check (seeded year, removed afterwards): XLSX export stored and
downloaded; weekly schedule with private link, forced due, run-due -> the link served a
valid XLSX with no session (no-store), bad token 404; cashflow over all dates with a
forecast, an opening entry carried forward; 36 journal entries all balanced (first four
months unavailable: seed has no COGS there); account rename appeared in the journal.
Fixed during the check: panel padding, narrow link / account inputs, missing period
filter on cashflow and the accounting export.
Not built: e-mail delivery (no sender), background schedule runs (worker, M9), QBO / Tally
formats (DISC-23), real payouts and the settlement bridge screen (M9), SCR-114 diagnostics,
SCR-116 help, SCR-117 PWA, SCR-118 explain, account settings tabs.

## 2026-12-15 — replica M8a: B2B slice 31a — tax masters, customers, invoices, credit notes, import (WP-31; REQ-106..109, REQ-113, REQ-180, REQ-182)

- Migration 0018_b2b_tax (additive; adapted from spec §3.7: product_master -> cost.product_variant,
  ws.warehouse -> inv.warehouse, supplier state / GSTIN / AATO / Udyam in tax.entity_setting,
  workspace_id on every table for RLS): tax.gst_state (37 public state codes), tax.india_fy(),
  tax.hsn_rate (maker != checker, btree_gist non-overlap), tax.entity_setting, tax.lut;
  b2b.territory, salesperson, customer (GSTIN format + state CHECKs), doc_series (DC-10
  external default | internal), doc_number_registry, invoice, invoice_line, credit_note,
  credit_note_line, import_batch, dedup_check, view b2b.v_posted_sales_fact. Triggers:
  FY from doc_date, document guard (legal transitions, maker != checker, posted immutable,
  compliance refs set once, cancel only with a posted full-value cancellation note), line
  guards (draft only), credit-note bounds. No DELETE grant on documents (draft lines only,
  guarded). Compliance flags are computed on read instead of a tax.compliance_flag table.
- Domain: tax/domain/gst.py (FY, GSTIN checksum, longest-prefix approved rate on the date,
  CALC-094 split, §3.1 quantise, CALC-102 flags, s.34 CN deadline); b2b/domain/documents.py
  (CALC-093 with CALC-023 allocation, freight at the principal line's rate, CALC-095,
  CALC-100 exact + window rule, internal numbers <= 16 chars). Golden adapters GV-105,
  GV-106, GV-107, GV-108, GV-113, GV-115, GV-144 (95 vectors through app code, 49 xfail).
- Services / API (/api/v1/b2b, /api/v1/tax): lookups, customers (masked GSTIN / PAN without
  tax.identifier.read), territories, salespeople, invoices (draft create / update / delete,
  acknowledge duplicate warning, approve = quantise + rates + LUT + duplicates, reopen, post =
  rate re-check 409 TAX_RATE_CHANGED + numbering, cancel, compliance refs, checker-only
  duplicate override), credit notes (bounded, GST on the invoice heads, external / internal
  numbers), import (validate_only writes nothing; commit drafts only, idempotent by SHA-256,
  formula cells refused), tax masters (rates propose / approve / unverified seed, entity
  settings, LUT, number series, compliance reminders). New permissions b2b.read, b2b.write,
  b2b.approve, tax.master.write, tax.master.approve, tax.identifier.read. Approval quantises
  the legal amounts (lines cannot change after leaving draft); posting re-verifies them.
- Web: pages/b2b/B2B.tsx (SCR-122 customers, SCR-123 invoice entry), Invoices.tsx (SCR-124
  register with detail, approve / post / reopen / credit notes / cancellation / references),
  Masters.tsx (SCR-128 tax masters, SCR-126 import). Seed: b2b/service/demo.py (FIX-B2B-001).
Checks: backend full run 355 passed + 49 xfailed, coverage 92 %; after one more test and a fix,
api/tests/b2b + golden 108 passed + 49 xfailed with app/b2b 93.5 % and app/tax 98 %; head
0018_b2b_tax, downgrade/upgrade exit 0; ruff clean; check_register ok; reference_calcs 155/155;
web 92 passed (16 files), build ok. Browser check with a maker and a checker (seeded, removed):
draft 10 x 1,000 less 10 % less 500 + 300 freight -> taxable 8,800.00, CGST = SGST 792.00; the
maker had no approve action; the checker approved and posted B2B/26-27/0001; AATO 15 cr raised
"IRN not recorded"; customers showed full GSTINs to the checker.
Bugs found by tests: TOTP single-use broke two-user tests (sessions are now swapped, not
re-logged); the import formula check rejected empty cells; the seed-rate loader passed text
dates to asyncpg (the "Load suggested rates" button would have failed).
Not built (slice 31b / later): receivables, TDS, aging, MSME, DSO, export invoices with FX
realisation, stock deduction, commission / ECL, contribution, price lists, B2B in the P&L and
the profit.order_exclusion on override, CON-33 lead pipeline (31c, conditional), Playwright
e2e. GST rates and thresholds remain UNVERIFIED until CA sign-off.

## 2026-12-15 — replica M8b: B2B slice 31b — collections, export FX, stock, commission, B2B in the P&L (WP-31; REQ-110, REQ-111, REQ-114, REQ-115, REQ-182)

- Migration 0019_b2b_receivables_export (additive): tax.entity_setting gains TDS rate and
  threshold, MSME payment days and export realisation months (⚠ CA); b2b.policy (DSO window,
  ECL loss rates, stock-deduction switch); invoice shipping-bill references (set once, guard
  replaced); b2b.receipt (append-only, reversal rows) and b2b.receipt_allocation (FX gain or
  loss per allocation; trigger: posted invoices only, never above the receipt or the
  outstanding); b2b.commission_rule; v_posted_sales_fact gains counterparty and freight rows;
  b2b.v_channel_order_exclusion; B2B stores tax-exclusive.
- Domain b2b/domain/receivables.py: incremental TDS, aging buckets, MSME (None = unknown), DSO
  (1 dp), export FX and deadline, COGS / free goods, contribution, realisation, ECL. Golden
  adapters GV-109, GV-110, GV-111, GV-112, GV-116 (100 vectors through app code, 44 xfail).
- Services / API: GET /b2b/receivables (aging, customer DSO / ECL / available credit, expected
  TDS, export realisation status, receipts), POST /b2b/receipts (FIFO or explicit), POST
  /b2b/receipts/{id}/reverse (checker), GET / PUT /b2b/policy, GET /b2b/performance (FY to
  date by default, computed server-side), POST /b2b/commission-rules; export invoices
  (export_lut / export_igst, currency + document rate, LUT check, realisation deadline);
  stock movements at posting through inventory.service.movements.
- Profit: build_book adds posted B2B documents from b2b.v_posted_sales_fact only (sales ex-GST,
  GST tax-exclusive, credit notes as refunds, free goods as expenses, freight charged and
  borne, period-method COGS); the consolidated view eliminates intercompany B2B sales; a
  checker's duplicate override excludes the Shopify draft / Amazon Business order; "all
  dates" starts at the first B2B document too.
- Web: pages/b2b/Collections.tsx (SCR-125 collections + policy, SCR-127 performance + rules);
  export fields on invoice entry; TDS / MSME / FEMA settings on Tax masters.
Checks: backend full run 365 passed + 44 xfailed, coverage 92 % (before three small fixes);
after them api/tests/b2b + golden + profit + reporting 164 passed + 44 xfailed and api/tests/b2b
18 passed with app/b2b + app/tax 94 %; head 0019, downgrade/upgrade exit 0; ruff clean;
check_register ok; reference_calcs 155/155; web 96 passed (17 files), build ok. Browser check
(seeded 8 posted invoices + a receipt, removed): collections ECL 1,529.88 = 1,72,634 x 0.5 % +
66,671 x 1 %; B2B P&L sales 2,59,305 incl. GST, shipping 3,600, COGS 1,47,000, tax 39,555,
gross profit 69,150, 8 orders; performance net sales 2,19,750 (= P&L ex-GST) and a 2 %
commission of 4,395.
Bugs found: the AATO setting was echoed with 4 decimals but validated with 2 (saving the Tax
masters form would fail); the B2B P&L was empty for "all dates" (start came from ledger orders
only); B2B freight borne was in gross profit but its line was hidden; intercompany elimination
must follow the consolidated entity view, not the stores left after a channel filter.
Not built: price lists, CON-33 drafts (31c), unrealised FX revaluation, TDS certificate
reconciliation, B2B regions by state (shown as IN), Playwright e2e.

## 2026-12-15 — replica M9: Shopify raw into the ledger, incremental sync, webhooks (WP-12 / WP-35; REQ-123)

- Queries (CON-05, Admin GraphQL 2026-07, re-validated with the Shopify dev schema validator):
  orders add processedAt, currency codes, tags, customer { id } (Level 1, salted hash only),
  total / subtotal / tax / discount / shipping money, taxLines, transactions (gateway, kind,
  status, amount) and refunds with refund lines (restockType, subtotal, tax); lines add tax
  lines. Page sizes keep one query under the 1,000-point cost cap. Facts recorded in
  integration/connector_contracts.md (CON-05 local implementation facts).
- Raw-write allow-list (safe_record) extended; e-mail / address / customer objects never stored.
- Migration 0020_shopify_normalize: connector sync cursor, sync_due, normalised-at and summary;
  ing.webhook_receipt (topic + id only), ing.gdpr_request (30-day due date); webhook lookup
  policy on ing.connector; UPDATE on inv.stock_snapshot for same-day re-counts.
- Mapping ingestion/domain/shopify_map.py (pure): item price = unit x qty as charged, line
  discount + order-level discount allocated by line value (CALC-023), line tax from tax lines,
  shipping and remaining tax on the first line, cancelled status kept, COD from gateway names,
  refunds per refund line plus an order-level (shipping) remainder, tax-basis aware; flags
  SKU_MISSING, DISCOUNT_RESTATED, TAX_LINES_EXCEED_TOTAL, REFUND_LINES_TRUNCATED. Unknown on
  purpose: sales channel (DISC-29), ship-to region (address is Level 2).
- Service ingestion/service/shopify_normalize.py: latest raw per object -> catalogue (reuse
  an internal SKU, else product + variant; SKU map with the Shopify variant id), inventory
  levels -> stock snapshots through inv.location_map, orders and refunds through the ledger
  writer (revisions; replay is a no-op), reconciliation raw vs ledger per store day.
- Sync: first run 60 days by created_at (read_all_orders: DISC-10), then updated_at since the
  cursor; a linked connection normalises automatically after each sync.
- API: POST /connectors/shopify/{id}/store (same market, one connection per store),
  /normalize, GET /reconciliation, GET /gdpr, POST /gdpr/{id}/handled; POST
  /webhooks/shopify/{id} (HMAC with the app client secret, dedupe by webhook id, GDPR topics
  logged, app/uninstalled -> revoked, others -> sync due).
- Web: pages/ShopifyReporting.tsx on each store card (link, bring into reports, daily check,
  privacy requests); page note updated with what is and is not read.
Checks: backend full run 370 passed + 44 xfailed, coverage 93 % (before the sync test); then
api/tests/ingestion 67 passed with app/ingestion 88 %; head 0020_shopify_normalize,
downgrade/upgrade exit 0; ruff clean; check_register ok; reference_calcs 155/155; web 98 passed
(18 files), build ok. Browser check with synthetic raw (no real Shopify access): linked the
connection, "Bring into reports" wrote 6 orders, 2 refund rows, 2 SKU links, 1 stock count and
listed the unmapped "Pop-up shop" location; every day matched raw; P&L sales 13,045.00 (6 x
2,349.00 - 1,049.00 refund), tax 2,148.00, 6 orders, 18 units, COGS missing until costs exist.
Bugs found by tests: the ledger revision cause must be 'ingest'; the app role could not update
a same-day stock snapshot.
Not built (blockers): Payments payouts / actual gateway fees (DISC-11), read_all_orders
backfill and bulk operations (DISC-10), sales channel / draft orders (DISC-29), ship-to
regions (Level 2), a background scheduler for sync_due, order-line removal on restatement.

## 2026-12-15 — replica M11a: Products & COGS completion and Refunds report (WP-09, WP-07)

- Migration 0021_cogs_completion: cost.cost_batch landed / duty_policy / cost_status /
  bundle_of; cost.batch_element, cost.bundle_component, cost.import_batch, cost.cogs_feed (RLS);
  ws.store refund_booking, refunded_cogs_policy, pending_returns_unsellable;
  cost.product.unsellable_recovery_pct.
- Domain costing/domain/rules.py (landed unit, duty as expense, bundle unit cost, identifier
  match, return cost, refund period) replayed by golden adapters GV-012, GV-013, GV-016,
  GV-122, GV-127, GV-138.
- API: GET /landed-cost, PUT /cost-batches/{id}/elements, GET/PUT /bundles, GET/POST
  /cost-import, GET /cost-export, GET/POST/PATCH /cogs-feeds, POST /cogs-feeds/{id}/run, PUT
  /stores/{id}/refund-settings, GET /profit/refunds-report. Derived bundle batches are read only
  (422 BUNDLE_BATCH_DERIVED). The P&L refund cell now restores COGS (CALC-009) and books by the
  store's refund_booking (CALC-082); unknown cost -> null.
- Web: pages/costs/CostTools.tsx (Landed cost SCR-022, Import / export + feeds SCR-023/025,
  Bundles SCR-024, Refunds SCR-034).
Checks: backend full run 382 passed + 38 xfailed, coverage 94 % (costing 90-100 %, feed fetcher
100 % after an added guard test); golden 106 passed / 38 xfailed; head 0021_cogs_completion,
downgrade/upgrade exit 0; ruff check clean (7 older files still want ruff format, untouched);
check_register ok; reference_calcs 155/155; web 102 passed (19 files), build ok. Browser check
(synthetic): bundle SYNTH-KIT-1 = 2,620 + 2 x 970 = 4,560, re-priced to 4,580 after landed
elements 90,000 + 5,000 + 3,000 over 100 units = 980 (estimate); import flagged an unknown SKU
and a formula cell, applied one valid row once; a feed at 127.0.0.1 was refused; refunds report
showed a pending return as a 560 loss and as 560 restored after switching to every item.
Not built: background scheduler for feeds, Google Sheets API (published CSV only).

## 2026-12-15 — replica M11b: Diagnostics, Help and Account settings tabs (WP-06, WP-08, WP-04)

Built with four parallel agents on disjoint files (two backend, two web), integrated here.
- API (no migration): app/platform/diagnostics.py — GET /diagnostics/jobs (redacted: error code
  only), GET /diagnostics/freshness (calcs.freshness, CALC-013 / GV-046; date sources count to
  the end of the day in the store timezone; refunds are not a feed and are not checked),
  GET /audit-log (paged, actor e-mail), GET/POST /privacy-requests (audit rows only, due in
  30 days); admin only (users.manage). app/platform/help.py — GET /help/calculations (in-scope
  register calcs; 503 HELP_CATALOGUE_UNAVAILABLE without the register file). Settings:
  retention_months 18-120, tax_basis patchable on stores, shipping_policy readable.
- Web: pages/settings/Diagnostics.tsx (Sync jobs | Freshness), pages/Help.tsx (glossary in
  original wording + calculations, search, #CALC-xxx focus), AccountSettings tabs with
  pages/settings/AccountTabs.tsx.
Checks: backend full run 395 passed + 38 xfailed, coverage 94 % (diagnostics 80 % in the full
run, 100 % alone; help 100 %; settings 90 %); head 0021_cogs_completion (no migration); ruff
clean; check_register ok; reference_calcs 155/155; web 114 passed (21 files), build ok. Browser
check (synthetic): failed job shows SHOPIFY_UNAUTHORIZED only; freshness per store with
Missing connector sync and stale FX; Help lists 100 calcs, no omitted ids, #CALC-014 focused;
retention 60 -> 24 shown in History; UK tax basis -> exclusive; export request due in 30 days.
Retry was not clicked in the browser (it would call a real Shopify host); covered by tests.
Not built: Parallel run tab (F-B16, CALC-051), lineage explorer and replay window (SCR-114),
Marketplaces tab (WP-38), Other tab, impact preview before saving, top-bar Help (?) entry.
Validation errors are 422 VALIDATION_ERROR app-wide (.claude/rules/errors.md says 400).

## 2026-12-15 — replica M11c: parallel run vs the reference tool's exports (WP-34)

Built with two parallel agents (pure domain module; web tab) while the migration, service and
API were written here; integrated and checked here.
- Migration 0022_parallel_run (spec §3.10, additive): rep.parallel_run (second-person CHECK on
  signed_off_by), rep.parallel_run_import (unique per run + sha256), rep.parallel_run_value,
  rep.parallel_run_tolerance, rep.parallel_run_result (appended per comparison); RLS on all.
- Domain reporting/domain/parallel_run.py: parse_export (day / month dashboards, observed compat
  line names only, formula cells refused, both decimal conventions, Indian grouping, empty never
  0), default_tolerance (spec table), compare (|ours - theirs| <= max(abs, pct x |theirs|);
  missing on one side is never within), exit_criteria.
- Service / API reporting/{service,api}/parallel_run.py: /parallel-runs CRUD, /imports
  (validate_only), /compare, /results, PATCH results (explain), /sign-off (403
  SECOND_PERSON_REQUIRED, 409 stale, 422 EXIT_CRITERIA_NOT_MET), /parallel-run-tolerances. Ours =
  profit.service.report.build_book for the store in its own currency (no FX); a period with no
  ledger rows is a real zero, missing COGS stays null and is not compared unless the export has it.
  The spec value sellerboard_mirror is stored; the wire uses "mirror" (no vendor name in the UI,
  web/tests/ip). Non-INR stores use abs 1.00 + default % until workspace tolerances are set.
- Web pages/settings/ParallelRun.tsx as the third Diagnostics tab; sign-off errors show the
  server message.
Checks: backend full run 452 passed + 38 xfailed, coverage 94 % (domain 100 %, service 96 %, api
82 % in the full run, 100 % alone); parallel-run API + domain 57 passed after the last edit; head
0022_parallel_run, downgrade / upgrade exit 0; ruff clean; check_register ok; reference_calcs
155/155; web 118 passed (22 files), build ok. Browser check (synthetic, India store Sep-Oct, as
configured): month export from our own figures with costs as positive numbers and advertising
off by 5,000 -> 11 of 12 lines exact, advertising out by 11.56 %; Promo reported as unrecognised;
explanation recorded; daily export (61 days) via the file picker -> every criterion met; sign-off
by the creator refused with SECOND_PERSON_REQUIRED.
Not built: dashboard_by_product / orders / pl_table export kinds, nightly recon job (compare runs
on upload or on request), PL_MODE_MISMATCH alert, data-quality bar link. Open item: real export
headers and cost sign convention need a sample export (treat as a DISC item).

## 2026-12-16 — replica M12: trust layer (data-quality bar, lineage drawer, Summary)

Built with four parallel agents (two backend, two web) and integrated here; no migration.
- API: reporting/{service,api}/quality.py GET /data-quality (profit filters and scope; checks
  only when there is an issue; severity order; money as 4-dp strings, signed like the P&L;
  FX missing nulls every amount); profit/{service,api}/explain.py GET /explain/{metric}
  (compat / CM, CALC ids checked against the register: COGS is CALC-005 because the book uses
  the period method; ROAS / POAS / MER added for the KPI cards, MER lists only spend until
  D2C sales is a metric); platform/help.py calculation() helper and _neutral() so register
  calc names reach the UI without the vendor name (Help and lineage).
- Web: components/DataQualityBar.tsx (pill + chips linking to the fix screen, last update
  per source, polite live region; collapse state is the only localStorage item),
  components/LineageDrawer.tsx (+ LineageButton on KPIs, tiles, P&L rows), pages/Summary.tsx
  (SCR-003 in the sidebar after Business overview).
Checks: backend full run 452 passed + 38 xfailed with 13 b2b setup errors caused by my
browser-check seed migrating the sandbox DB at the same time (CREATE ROLE race); b2b rerun alone
18 passed, 94 %; explain / quality 100 % / 99 % / 100 %; ruff clean; check_register ok;
reference_calcs 155/155; web 142 passed (24 files), build ok; affected tests rerun after the
browser fixes (12 backend, 40 web). Browser (synthetic, MTD): bar "3 issues" -> Unclassified
fees 4 (-7,483.53), Missing COGS 1, Estimated ad spend 60; Net profit drawer CALC-051 with "-"
(COGS missing) and inputs; Gross profit level lists the compat lines in signed order; Summary
shows Total + 4 stores with EUR / GBP source amounts. Docker Desktop's engine stopped during the
first run; the user restarted it.
Not built: Summary tab / selection memory, XLSX export, Refunds / Estimated payout tiles;
role-based hiding of lineage source rows; worked examples in the drawer; links from source rows.
Debt: reporting/service/quality.py imports a private helper from app.platform.diagnostics.

## 2026-12-16 — replica M13: channel & entity mix, targets (WP-36, WP-32)

Domain calcs written here first (calcs.shares, consolidate, variance, period_end_fx,
unrealised_profit; golden adapters GV-114, GV-120, GV-121, GV-139, GV-148 -> 5 fewer xfails),
then three parallel agents (mix backend, targets backend, web) integrated here.
- Migration 0023_targets (additive; creates schema profit): profit.target per spec section 3.11
  without consolidation_group_id (no such table; consolidated = whole workspace) and without
  mer; profit.target_lock (approved version is read-only); RLS.
- API: GET /profit/mix (CALC-101 / 100 / 110 / 081; IC split by the view's counterparty entity,
  the same rule add_b2b eliminates with; IC_MISMATCH flag; document numbers read through the B2B
  services, newest 500); /targets, PUT /targets, /targets/import, /targets/copy-last-year,
  /targets/lock, /targets/progress (CALC-107 / 045; ad spend is a budget cap; counts as
  {"count": n} everywhere).
- Web: pages/profit/Mix.tsx, pages/Targets.tsx, MTD tile target rule in Overview; nav entries
  after Profit & loss; B2B invoice focus link; quality-bar chips now name their source.
Checks: alembic upgrade / downgrade -1 / upgrade ok, one head 0023_targets; backend full run 477
passed + 33 xfailed, coverage 95 % (mix 100 %, targets 97-100 %, calcs 96 %); ruff clean;
check_register ok; reference_calcs 155/155; web 162 passed (26 files), build ok; component tests
rerun after the chip fix (12). Browser (synthetic, November): India IC sale 47,200.00 (10 x
4,000 + 18 % GST) in its row, elimination -47,200.00, consolidated 8,81,971.62; entry
B2B/26-27/0001 India -> UK; unrealised unknown (not zero); November sales target 10,00,000 ->
variance -1,18,028.38 (-11.8 %), off track.
Not built: mix XLSX export, sorting, breadcrumb, remembered toggles; targets drilldown,
salesperson scope, distribute mode, export; intercompany purchase flag on POs (needed for
matching and CALC-110 unrealised profit).

## 2026-12-16 — Shopify connection fixes and background sync worker (WP-12, CON-05)

- Connect errors: a refused client-credentials token request is SHOPIFY_CREDENTIALS_REJECTED
  with Shopify's short OAuth code (shop_not_permitted / app_not_installed /
  application_cannot_be_found, JSON or "Oauth error <code>" text); SHOPIFY_WRITE_SCOPE_REJECTED
  names the write scopes (the read-only rule stays). setup_shopify_credentials.py can switch a
  pending connection between client credentials and an offline token (SWITCH / CLIENT, audited).
- Worker (four parallel agents, integrated here): settings sync_runner / sync_interval_minutes /
  sync_timeout_seconds; POST /sync stores params {requested_by, trigger} and, in worker mode,
  only queues; migration 0024 (ing.claim_sync_job, ing.due_sync_connectors,
  ing.fail_stale_sync_jobs; SECURITY DEFINER, EXECUTE to app_rw only); app/ingestion/worker.py
  + scripts/run_sync_worker.py (--once); connections expose sync_runner, next_sync_at,
  sync_interval_hours; jobs expose trigger; Channels cards show worker state and schedule.
- Fixes found while integrating: record_page replaced sync_job.params (requester lost, so the
  scheduler could never run) -> merged; run_sync uses settings.sync_timeout_seconds. The user's
  earlier syncs failed at exactly 10 minutes: the first full sync of the UK store exceeds 600 s.
- agentation dev dependency rendered only in development (absent from the production build).
Checks: backend 495 passed + 33 xfailed, coverage 95 % (worker 91 %); head 0024_sync_worker;
ingestion 85 passed; ruff clean; check_register ok; reference_calcs 155/155; web 167 passed,
build ok. Local: .env switched to worker mode (git-ignored), local DB migrated to 0024, API and
worker running; the worker swept one abandoned in-process job to SYNC_INTERRUPTED.
Deployment note: the migration role must be superuser or BYPASSRLS for the definer functions.

## 2026-12-16 — free-item removals are not returns (CALC-053 / 077 / 009)

First real store data (UK Shopify, 1,408 orders) showed 658 refund lines that move no money on
zero-priced order lines (free gifts, subscription placeholder SKUs; restock NO_RESTOCK): Shopify's
record of taking a free line off an order. They inflated % refunds to 29.9 %. Owner decision
(2026-12-16): exclude them from returned units. profit/repo/read.py FREE_ITEM_REMOVAL predicate
(refunded amount, tax and shipping all 0 AND order line price 0) applied in refund_aggregates,
return_lines and the refunds report; ledger rows are kept as evidence. A paid item returned with
no money (exchange) still counts. Test api/tests/profit/test_free_item_removal.py (2).
Checks: profit / costing / golden / reporting / moneyback 277 passed + 33 xfailed; ruff clean.
Local result: returned units 705 -> 22, % refunds 29.9 % -> 0.93 %; sales unchanged.

## 2026-12-16 — architecture plan approved; web phase 0 + API B0 guards

Studied system-design-journey (frontend boilerplate + backend apps), Atomic Design ch. 2 and
Atlassian's design-system-with-AI approach; plan in WEB_ARCHITECTURE_PLAN.md, decision in
DECISIONS.md (Tailwind v4 dev deps approved; Redux, CSS Modules, mocks-first not adopted).
Added web/src/test/guards/structure.test.ts (raw controls in pages, page -> page imports, fetch
outside services/http, storage outside services/storage, layer direction, arbitrary colours,
folder contract; count ratchet), web/docs/{conventions,components,templates,review-checklist}.md
and a pointer in web/AGENTS.md. API: api/tests/architecture/test_layers.py + allowlist.json
(ast; sql-outside-repo, domain-purity, api-imports, cross-context, module-size; count ratchet;
platform/audit.py and platform/database.py are permanent SQL exceptions), templates
docs/architecture/{context-README-template,lld-template}.md. No app code changed.
Checks: web vitest 28 files / 171 passed, tsc -b exit 0, build ok; API architecture guard
12 passed, ruff clean; pytest --collect-only 542 collected; check_register exit 0. Full API
suite NOT RUN: test Postgres (55432) not running; the change touches tests/docs only.

## 2026-12-16 — web phase 1 (Tailwind) + unslop rules + API B1 (shared HTTP deps)

- Web (80a46ee): Tailwind 4.3.5 + @tailwindcss/vite (dev, MIT) mapped onto tokens via
  `@theme inline` with defaults reset; no Preflight; app.css in `@layer legacy` below utilities.
  Browser check: Business overview and Import / export unchanged at desktop and 375x812, only the
  pre-login 401 in the console. utils/cx; dev-only /dev/components (dark / light / RAMA, axe);
  Vitest includes *.Tests.ts(x). web/docs/visual-quality.md adapts unslop (Damir Sokolovsky,
  CC BY 4.0) in polish mode with an audit of today's UI; guard rule `visual-slop` (0 allowed).
- API B1 (parallel agent, verified): app/workspace/api/deps.py -> app/platform/http/deps.py
  (shim kept; 23 importers moved); its two queries -> workspace/repo/access.py via
  workspace/service/rbac.py; profit router helpers (Filters, PERIODS, money, ratio) ->
  platform/http/report_query.py; tax router helpers -> platform/http/records.py (run_read /
  run_write); own-repo imports in profit / customers / inventory routers go through service
  aliases (profit/service/projections.py). Allow-list: cross-context 21 files -> 0,
  api-imports 6 -> 2 files, sql-outside-repo 47 -> 46 files.
Checks: web 30 files / 173 passed, tsc clean, build ok. API: throwaway PG16/Redis7 on
55432/56379; full suite 509 passed, 33 xfailed before and after; OpenAPI document byte-identical
before/after (re-generated independently); architecture guard 12 passed; ruff check clean;
check_register exit 0. mypy not installed in the venv (NOT RUN).

## 2026-12-16 — web phase 2: component layers + costs screens migrated (visible)

- New layers (Tailwind, visual-quality rules, tests next to each, catalogue entries):
  atoms Button / IconButton / Input / Select / Textarea / Checkbox / Badge / Money / Text;
  molecules Field / Panel / Notice / StatCard; organism DataTable; templates EmptyState /
  ErrorState. Theme fix: resetting --font-* had cleared font weights (font-medium was a no-op);
  weights 400/500/600, radius scale 4/8/12/16 and ease-standard added to design/tailwind.css.
- Shared helpers out of pages: utils/format (percent, multiple, signedPercent),
  components/atoms/Money (MoneyText), hooks/useRunner, services/http/downloadFile; 27 files
  re-pointed; page -> page imports 23 -> 0; fetch in Reports -> services/http.
- Costs group migrated by four parallel agents, verified here: pages/costs/{Products,
  CogsBatches, FeeMapping, LandedCost, Bundles, CostImport, RefundsReport, Expenses, Courier,
  ShippingProfiles (+Parts/ReturnProfiles), PaymentFees, OrderRules}/X.Layout.tsx + X.Types.ts +
  X.Tests.tsx + index.ts. CostTools.tsx, Fulfilment.tsx, costs.test.tsx and cost-tools.test.tsx
  removed (every describe/it name and REQ id kept in the new tests); App.tsx imports the folders and
  wires the courier actuals block into SCR-033. Visible changes: Panel sections with header
  actions, labelled fields, new tables with muted meta lines, stat cards on the refunds report,
  edit forms for batches / landed cost in a panel instead of inline rows.
- Guard: TIGHTEN_GUARD=1 mode (lowers caps only); new rule visual-class-in-page with a legacy
  baseline; allow-list 56 -> 31 entries before the new rule's baseline; costs group has none.
Checks: web 57 files / 199 tests pass, tsc -b clean, build ok; browser: Products, Import / export,
Expenses, Refunds, Shipping profiles on the UK workspace (dark, desktop).

## 2026-12-16 — web: every screen group migrated to the atomic layout

- Shared prep (committed separately): ConfirmDelete molecule, Panel as form, useRunner reloads
  on 409; Flags molecule, utils/pnl, utils/geo out of pages/profit.
- Five parallel agents migrated profit (9 screens), b2b (7), settings (5 incl. Parts for account
  tabs and parallel run), channels (1 + Parts/ShopifyReporting) and reports (4), inventory (6),
  customers (4), exceptions (4). New shared components from that work: molecules Tabs,
  ToggleGroup, ShareBar, MetricTile, TargetRule; organisms ReportTable, RegionTileMap (barrels,
  registry and catalogue updated here). 14 re-export shims removed; App.tsx imports screen
  folders directly. Old per-group test files moved into <Screen>.Tests.tsx (names / REQ ids kept).
- Fixes during integration: Panel header/footer are divs (in a form they became duplicate
  banner/contentinfo landmarks); Tabs points only the selected tab at its panel; StatCard actions
  slot (Overview lineage / details buttons inside the card); SVG allow-list and ASSETS.md paths.
- Visible: titled panels, Badges for statuses, StatCards for KPIs, sentence-case headings
  (several uppercase eyebrows dropped), delete confirmation on schedules and cash entries.
Checks: web 92 files / 223 tests pass, tsc -b clean, build ok; browser on the UK workspace:
Business overview, B2B invoices, Users & access, Stores & data sources (dark, desktop).
Guard allow-list: 6 entries left (Login, Stub, api.ts fetch, two storage reads).

## 2026-12-16 — web phases 4-6: services boundary, app chrome, legacy CSS removed

- Phase 4 (0384315): api.ts / costsApi.ts / profitApi.ts / xlsx.ts / shell/filters / shell/nav split
  into services/{http,auth,costs,profit,storage}, hooks/{useApiGet,useReportFilter},
  utils/{reportFilter,xlsx}, config/nav (127 importers re-pointed by symbol; routes.ts and the
  generated screen contracts stay at src/ root, their paths are named by the spec packs).
- Chrome (e030f8a, two parallel agents, verified): templates AppShell / AuthLayout; organisms
  Sidebar, TopBar, CommandPalette, ScreenContractDrawer, ReportFilters, Dialog, DataQualityBar,
  LineageDrawer; molecules ThemeToggle, MorePopover, ChoiceCard, PasswordInput; atoms When, Brand;
  hooks usePreference, useWorkspaceDirectory; pages/auth/{Login,WorkspacePicker} (copy unchanged).
- Phase 6: design/app.css deleted; Tailwind Preflight + design/base.css (body, placeholder, focus
  ring, thin token scrollbars, reduced motion). CSS bundle 44 KB -> 31 KB. Fixes from the browser
  check: tab strip stray vertical scrollbar (overflow-y-hidden), top bar overflowing at 375 px
  (wrapping action row; Ctrl K hint from sm). Guard allow-list empty.
Checks: web 106 files / 245 tests pass, tsc -b clean, build ok; browser: workspace picker, Business
overview (dark + light), Expenses, 375x812 layout measured (document width == viewport).

## 2026-12-16 — API B2: costing context split (behaviour-preserving)

costing/api/routes.py (1,762 lines, 39 SQL calls) and api/costs.py (410, 6 SQL) became thin
routers products / fees / expenses / fulfilment / order_rules / costs (largest 196 lines) with all
24 models in api/schemas.py (three clashing model names keep their pre-split OpenAPI schema names
via __module__); services per use case (products, costs, feeds, fees, expenses, fulfilment,
order_rules, stores, records helpers); all 70 SQL statements moved verbatim to costing/repo/*
(products, batches, bundles, imports, feeds, fees, expenses, fulfilment, payment_rules,
order_rules, return_costs, stores, common). costing/README.md from the context template. Known
leftover: repo/stores.py and repo/fees.py still write ws.store and ledger.fee_taxonomy directly
(to move behind the workspace / ledger services in a later phase).
Checks: OpenAPI byte-identical (agent and re-generated independently); full suite 509 passed /
33 xfailed before and after; architecture guard 12 passed with every costing entry removed; ruff clean;
check_register exit 0.

## 2026-12-16 — API B3: all remaining contexts split (six parallel agents, worktrees)

Six agents, each in its own git worktree (.tmp/wt/b3-*, shared venv via UV_PROJECT_ENVIRONMENT) with
its own throwaway Postgres 16 (55441-55446) and Redis db index, split b2b + tax, workspace + platform,
ingestion (+ connector registry service/registry.py), reporting + alerts, inventory + customers, and
ledger + moneyback + profit (profit/service/report.py 803 -> 231 lines: book, fulfilment, cells, fx,
periods; report.py re-exports old names) into thin routers, schemas.py, services and repo modules;
every SQL statement moved verbatim (agents AST-compared all text() literals); READMEs per context;
clashing OpenAPI schema names pinned. Branches merged with no conflicts; caps lowered by a lower-only
script: the API architecture allow-list is now EMPTY.
Checks on the merged code: OpenAPI byte-identical to the pre-B3 dump; architecture guard 12 passed;
ruff check clean (8 pre-existing unformatted files untouched by B3: alembic env/0001/0002 and five
old tests); check_register exit 0; reference_calcs 155/155; golden 111 passed / 33 xfailed per agent;
worker import ok; full suite on the merged code 509 passed, 33 xfailed (exit 0).
Known leftovers (pre-existing cross-context writes, now visible in repo modules): costing/repo/stores.py
(ws.store), costing/repo/fees.py (ledger.fee_taxonomy), ingestion/repo/normalize.py (cost.*,
inv.stock_snapshot), ingestion/repo/courier.py (ledger.fulfilment_tracking); profit/repo/read.py 541
lines (tests import it by name).

## 2026-12-16 — Products: Hide / Show hidden (SCR-020, REQ-021)

Owner asked to remove the team's test products from the app. Per the spec (UI atlas SCR-020 bulk
actions Hide / Show hidden, default filter "Hidden = excluded"; data dictionary product.hidden) and
the cookbook's display-filter rule, hiding is a display filter: hidden products leave the Products
table and the data-quality "Missing COGS" check; their orders and costs stay in every total (test
orders leave totals through Order rules, CALC-090). Shopify sync never writes cost.product.hidden,
so the flag survives syncs. No migration (column existed since 0007).
- API: PATCH /products/{product_id} {revision, hidden} (costing.write, CSRF, demo read-only,
  409 REVISION_CONFLICT on a stale revision, audit product.hidden / product.shown);
  GET /products adds product_revision; reporting quality skips hidden variants via
  costing.service.products.hidden_variant_ids.
- Web: Products screen row checkboxes, Hide selected / Show selected, "Show hidden products (n)"
  toggle, Hidden badge, footer note on totals.
- Tests: costing (hide audited + revisioned, totals unchanged; reader 404, demo 403, extra field
  rejected), data quality (hidden products leave COGS_MISSING, other checks identical), web (5).
Also: restarted the background sync worker (it had stopped with the previous session; the last
sync was 10:22 local); the API on :8000 is a separate --reload process left as is.

## 2026-12-16 — API B4: flow LLDs

Four parallel agents wrote docs/lld/{shopify-sync-job (346 lines), cost-import (244), profit-book-build
(255), b2b-post (369)}.md from the code at 9eb3efa using docs/architecture/lld-template.md (call graph,
mermaid sequence with retry / failure branches, state machine, data touched, edge cases found in code,
errors, tests + gaps). Verified here: every register ID valid (same rules as check_register, which
does not scan docs/lld/), no omitted / retired scope, no PII or secret patterns, 113 / 113
path::function references resolve. docs/lld/README.md indexes them and lists the findings; the
cost-import same-date duplicate was confirmed in code (manual entry has _ensure_unique, import does
not; non-unique index; COGS lookup ORDER BY receipt_date DESC LIMIT 1 without tie-break).

## 2026-12-16 — fix the two High LLD findings

- Cost import (WP-09):
  - `run_import` now enforces one live batch per product and date, as manual entry does.
  - A repeat inside the file is rejected as DUPLICATE_ROW.
  - An existing batch with a different cost is rejected as BATCH_EXISTS ("edit it on COGS
    batches or use a new date").
  - An existing batch with the same cost is skipped and counted as `unchanged`.
  - Commit inserts only new batches.
  - New repo reader: `costing.repo.imports.batches_on`.
  - Every "latest batch on or before a date" lookup now breaks ties deterministically by
    `created_at DESC, id DESC`, so the most recently entered batch wins. That is 11 queries
    across b2b, profit, costing, inventory and moneyback.
  - Web: the import result shows the unchanged count.
- FX_MISSING (WP-34): money ratios are now null when the FX rate is missing, instead of being
  computed from placeholder-zero sums.
  - New helper `views.fx_ratio`, used by `metrics_out` and the lineage drawer.
  - Unit ratios such as `pct_refunds` are kept.
  - Tile `sales_vs_prior` delta and pct are null when either side lacks FX (`views.sales_change`).
- Tests:
  - Costing: same-date import cases, and latest-entered batch wins.
  - Profit: FX-missing ratios in metrics and in the drawer; tile change unit test.

## 2026-12-16 — fix the five Medium LLD findings

- Expense allocation (WP-10): a workspace-wide indirect expense split on a day when any target
  store's sales lack an FX rate is flagged FX_MISSING (null money), not re-weighted silently.
- Lineage sources (WP-34): the refund count applies FREE_ITEM_REMOVAL, as the report does.
- Sync (WP-12): `sync_jobs.finish` only touches queued / running jobs. A manual insert uses
  ON CONFLICT DO NOTHING; a race with the scheduler answers 409 SHOPIFY_SYNC_ACTIVE.
- B2B (WP-31): a second cancel answers 409 INVALID_STATE_TRANSITION and keeps the cancel fields.
- Cost import (WP-09): commits take `pg_advisory_xact_lock` per workspace; a concurrent commit of
  the same file answers already_applied.
- Tests:
  - New file `profit/test_expense_allocation_fx.py`.
  - New tests: lineage vs refund report; late finish after the sweep; scheduler race 409;
    second cancel; concurrent commits.
  - Each new test was checked to fail on the previous code.

## 2026-12-16 — WP-15 warehouses, location mapping and scheduled stock feeds

Owner request: map the 4 unmapped Shopify locations and pull location stock from a Google Sheet
on a schedule. Migration 0025_stock_feeds (additive). Inventory API: warehouses CRUD (no delete),
location mapping with "not stock", stock feeds with validate / run now; worker runs due feeds
(interval per feed, default 6 h). Stock source per warehouse prevents double counting. Web tabs on
SCR-064 and a "Map locations to warehouses" button in the Shopify reporting summary. Rebased onto
wp-03/architecture-phase-1 at the start of the web port (costing untouched; feed_fetch copied to
app/platform).
Checks: see the commit message (API full suite on a throwaway Postgres 16 / Redis 7, ruff,
architecture guard, tsc -b, vitest, build, check_register, reference_calcs).

## 2026-12-17 — fix the Low LLD findings (owner decisions)

- Error codes (WP-03):
  - `app.errors.ERROR_CODES` lists 137 envelope codes.
  - The OpenAPI `ErrorDetail.code` enum is built from it.
  - `tests/platform/test_error_codes.py` scans the source for raised codes and checks the enum.
- Validation: `VALIDATION_ERROR` is 400 everywhere (FastAPI handler, 44 service raises, courier
  file errors); a test guards it. Domain rules stay 422.
- B2B (WP-31):
  - The maker may post an approved document (spec §7.4); approval is still maker != checker.
  - Web: Post shows for anyone with `b2b.approve`.
- If-Match (spec §6.3): new middleware `platform/http/if_match.py` accepts `If-Match: "rev-N"` on
  every revisioned write. The body / query `revision` still works; a mismatch is 400.
- Sync retries (WP-12, spec §5.3 / §7.1):
  - Migration `0026_sync_retry` adds `attempt` and `next_retry_at`, and the claim waits for the
    retry time.
  - Backoff 30 s -> 24 h, 8 attempts, then dead (failed + `SYNC_DEAD`, last error kept).
  - New alert rule `SYNC_DEAD` (RB-02).
  - Sync now cancels a waiting retry.
  - Channels shows "retrying" with its time, and "dead".

## 2026-12-17 — cover the LLD test gaps

Four parallel agents, each in its own worktree with its own Postgres, wrote tests only. The work
was then cherry-picked here:

| Area | Tests added |
|---|---|
| Sync job | 9 gaps |
| Cost import | 9 gaps |
| Profit book | 3 tests |
| B2B post | 6 gaps |

New infrastructure:
- `api/tests/contract/CON-05/`: a synthetic cassette replayed through the real `ShopifyClient`.
- `api/tests/contract/scan_cassettes.py`, with its own test.

Bugs the tests found, fixed here:
- WP-08: `book.add_b2b` set an unknown free-of-charge cost to 0. `Components.variable_expenses`
  can now be null, and expenses, net profit and ROI go out null (GV-018). Cashflow treats an
  unknown cost as 0 cash, as it already does for shipping.
- WP-12: `run_sync` let a revoke between the probe and the config write be overwritten to
  `connected`; it now stops on any status other than `connected`.

Docs:
- LLD "Gaps" sections replaced by the tests that close them.
- `b2b-post.md` updated for the maker-post rule.
- `profit-book-build.md` updated for 400 validation.
- Open items:
  - the cost import code gaps;
  - the scanner flags three doc placeholders;
  - Today / MTD need a clock seam to be tested.
- Follow-up the same day: three doc placeholders reworded to allow-listed values, so
  `scan_cassettes.py` runs clean on its default targets:
  - `supplier-alpha@example.test` in the UI atlas;
  - `synth-in.myshopify.com` in spec §2;
  - `synth-store.myshopify.com` in the local Shopify runbook.
- `scan_cassettes.py` added as the `scan-cassettes` pre-commit hook. It runs on changes under
  `api/tests/`, `web/tests/`, `docs/` and `prompts/`, and CI runs it through
  `pre-commit run --all-files`. A probe file with a real-looking e-mail was blocked, with only
  `file:line: kind` printed.

## 2026-12-17 — remaining engineering follow-ups

Three parallel agents in their own worktrees and databases, cherry-picked here, plus one part done
directly.

- WP-03, cross-context writes: moved behind owning services.
  - `ledger.fee_taxonomy` and `ledger.fulfilment_tracking` -> `ledger.service.records`.
  - `ws.store` -> `workspace.service.settings`.
  - Shopify catalogue -> `costing.service.products`.
  - Shopify stock -> `inventory.service.stock_feeds`.
  - New guard rule `foreign-write` in `api/tests/architecture/test_layers.py`.
  - Documented exceptions (`FOREIGN_WRITES`): demo seeders, `ledger/repo/raw.py` -> `ing`, and
    `ledger/repo/events.py` -> `ads.ad_spend_day` (no advertising package yet).
- WP-09, cost import:
  - Matching now goes through `domain/rules.py::match_master` (CALC-087).
  - Optional `ean` / `upc` columns, using the existing `cost.sku_map` columns.
  - Feed runs persist their first 200 row errors (migration `0027_cogs_feed_errors`, additive);
    the Feeds screen shows them under "Problems".
  - `AppError` takes optional `details`.
- WP-32, web:
  - Cost, shipping, return, supplier, cashflow and PO forms default to the store currency, else
    the reporting currency, via `useFormCurrency`; when neither is known, the user must choose.
  - The refunds report shows `order_ref` (`#<number>` from the gid until Shopify order names
    are fetched).
  - Every screen is lazy-loaded with `React.lazy`: largest chunk 643 kB -> 293 kB, no size warning.
- WP-08: Today / Yesterday / MTD / Last month tiles pinned through the `report.today_in` seam,
  including the store timezone and FX_MISSING tile changes over the API.
- Deferred, each with its reason:
  - closed-period guard: period close is not built;
  - Shopify order name and variant barcode: need CON-05 contract entries and a new cassette.

## 2026-12-17 — CON-05 order name and variant barcode

- Contract: `integration/connector_contracts.md` CON-05 now lists Order `name` and ProductVariant
  `barcode`. Both were checked on Shopify's 2026-07 reference: `name` is `String!`; `barcode` is
  `String` and not deprecated in 2026-07. A newer schema deprecates `barcode` for
  `barcodes { type value }`; that switch is recorded as an upgrade note.
- Sync:
  - The queries request both fields, and raw-write keeps them (neither is customer data).
  - `Order.order_name` goes through the ledger writer into `ledger.order_header.order_name`
    (migration `0028_order_name`, additive).
  - `external_reference` stays reserved for CALC-100.
  - Barcode -> `cost.sku_map.ean` / `upc` by GTIN length, filled only where empty
    (`costing.domain.rules.barcode_keys`, `costing.service.products.fill_barcodes`).
- Use:
  - The refunds report and Order items show the name, and Order items search matches it.
  - Courier charges match `#1001` against the order name. Before this, a Shopify order could
    never match by reference, because the stored id was a gid.
- Tests:
  - The CON-05 cassette carries `name` and `barcode`, and the contract test asserts raw, ledger
    and SKU-map values and the query text.
  - Also: barcode-length mapping; a courier match by name; refund labels prefer the name.

## 2026-12-17 — WP-07 period close (REQ-174, CALC-024, GV-025)

- Migration `0029_period_close` (additive): `ws.period` (spec DDL + `revision`, workspace RLS,
  unique NULLS NOT DISTINCT), `ledger.refund_event.recorded_at` / `ledger.fee_event.recorded_at`,
  SQL `ws.closed_before` / `ws.posted_day`, trigger `cost.cost_batch_period_guard`.
- API `GET/POST /periods`, `POST /periods/{id}/close` (close_hash = sha256 of every active
  store's month totals in store currency), `/reopen` (finance.period.reopen, latest closed month
  only, audited), `GET /periods/{id}/drift`; alert rule `CLOSED_PERIOD_DRIFT`.
- Profit book buckets orders / refunds / fees on their posted day: facts recorded after their
  month closed post to the earliest month open at record time (lineage `ORIGINAL:<month>`,
  listed as `late_postings`). Restatements of closed-month orders are held by the writer.
  Cost batches and expenses that would change a closed month answer 422 `PERIOD_CLOSED`.
- Web: Periods tab on SCR-101 Account settings. GV-025 replayed in `test_vectors.py`.
- Fixed on the way: PATCH /expenses without `amount` nulled the amount (500).

## 2026-12-17 — merge: period close + WP-31 leftovers

- Two parallel agents in their own worktrees and databases; their work was cherry-picked here.
- The B2B migration was renumbered `0029_b2b_price_lists` -> `0030_b2b_price_lists`
  (down_revision `0029_period_close`), so the chain is 0028 -> 0029 -> 0030.
- Added at merge: B2B invoice and credit-note posting checks that the document month is open
  (422 `PERIOD_CLOSED` with the suggested month; spec §7.4 step 1), with a test in
  `test_b2b_post_gaps.py`.
- Conservative build choices that need owner confirmation are recorded in DECISIONS.md
  2026-12-17.

## 2026-12-17 — WP-07 period close per store (owner decisions)

Branch `wp-07/period-close-v2`, migration `0032_period_close_store` (additive; down_revision
`0030_b2b_price_lists`). Months close per store in the store's timezone; workspace-level rows
from 0029 stay readable and count for every store. Restated orders of a closed month keep their
frozen lines; the difference goes to `ledger.order_restatement` and posts to the store's first
open month (ORIGINAL:<month>). Database triggers refuse settings that would change a closed
month (profiles, payment-fee rules, inclusion rules, fee taxonomy, FX rates, store P&L
settings) and the cost-batch guard is per store; expenses and B2B posting check the store.
Periods tab: store column, store filter, store picker on "Add month", restated-order counts.

Checks run on a throwaway PostgreSQL 16 (port 55471): alembic upgrade / downgrade -1 / upgrade,
one head; pytest profit, golden, costing, ledger, ingestion, b2b, architecture and
platform/test_error_codes; ruff check api; check_register.py; reference_calcs.py 155/155;
web `tsc -b` and vitest (settings + guards). Full suite not run here (run after merge).

## 2026-12-17 — module pipeline merged (owner Q&A per module)

- Modules were built in parallel worktrees as soon as each one's questions were answered:
  1. period close per store with restatement deltas and settings guards (migration
     `0032_period_close_store`, renumbered from 0031 at merge);
  2. B2B discount reason, price-list import and TDS per customer x quarter
     (`0031_b2b_discount_tds`);
  3. Hypothesis dev dependency and property tests;
  4. sign-in copy;
  5. the `*` grant confirmed, and the PR description prepared at `.tmp/PR_DESCRIPTION.md` for
     the owner.
- At merge:
  - the DECISIONS.md conflict was resolved (both entries kept);
  - the period-close invariant was converted to Hypothesis;
  - Hypothesis found an allocation remainder bug, which was fixed (`calcs.allocate`: largest
    weight).

## 2026-12-17 — WP-37 manual ad spend (ESTIMATE)

- Owner request: ad spend typed as an indirect expense did not reach Advertising / ROAS / POAS /
  MER / TACOS. Added manual ad accounts, monthly totals spread over the month's days and a daily
  CSV import (validate then commit), writing `csv_upload` spend through the ledger writer
  (`app/advertising`, `/api/v1/ad-spend/*`, migration `0033_manual_ad_spend`), and a "Manual ad
  spend" tab on SCR-030. Design in DECISIONS.md.

## 2026-12-17 — WP-09 merge a duplicate product into the real product

- Owner request: £0 subscription duplicates blanked net profit through missing COGS. Added
  `cost.variant_merge` + `cost.effective_variant()` (migration `0034_variant_merge`), the
  merge / unmerge API (`/products/variants/{id}/merge`, `MERGE_INVALID`), the effective variant in
  every profit line / refund / restatement reader, inventory velocity and data quality, and the
  "Merge into…" / "Undo merge" / "Show merged products" controls on SCR-020. Open months only;
  closed months and their close hash are unchanged. Design in DECISIONS.md.

## 2026-12-18 — run-and-audit pass (500s on the dashboard; four parallel audits)

- Root cause of the 500s on `/profit/*`, `/products`, `/data-quality` after 0034: report queries
  called `ws.posted_day` (~0.1 ms) up to three times per order line and `cost.effective_variant`
  per line; the local DB also had no planner statistics (never ANALYZEd), so Postgres
  nested-looped every order against every order line. Five parallel dashboard requests then
  crossed the 5 s `statement_timeout`. Fixed: the posted-day CASE asks the closed-month question
  inline (only moved rows call the function), merges are skipped by a once-per-statement
  InitPlan, variant laterals use `OFFSET 0` (index scans kept), the product list counts units in
  one grouped pass, `data_as_of` reads per connector; migration `0035_report_indexes` adds
  `ledger.fee_event(order_id)` and `ing.raw_payload(connector_id, received_at)` and ANALYZEs the
  ledger. Real store: P&L 5.2 s -> 0.4-0.7 s, data quality 6.2 s -> 0.4 s, products 1.4 s -> 0.1 s.
  SQL fragments moved to `profit/repo/days.py` (module-size rule).
- Audit fixes: a merge now bounds `effective_from` by posted B2B lines too (could change a closed
  month); `GET /periods` and `/drift` need profit.read over all markets; the hidden manual ad-spend
  connector answers 404, not 500, on connection routes; month key year 0000 is a 400; web: error
  boundary around lazy screens, malformed %-escapes show "page not found", tables keep sr-only
  labels inside their scroll box (390 px), dropped connections retry once, return profiles /
  collection policy / price-list lookups show their load errors, the product table clamps its page
  after a filter change, the chart line breaks at missing periods.

## 2026-12-18 — WP-02 ESLint (owner approved)

- `npm run lint` = ESLint 9 flat config (`web/eslint.config.js`): JS + typescript-eslint
  recommended and the React hooks rules (type-aware rules off; `tsc -b` gates types). New exact
  dev dependencies: eslint, @eslint/js, typescript-eslint, eslint-plugin-react-hooks, globals.
  Pre-commit hook `web-lint`. Findings fixed: two memo dependencies that changed every render
  (Products, Regions); two justified exceptions (lazy screen props, XML control-character strip).

## 2026-12-18 — WP-08 courier window and shared book lookups

- `read.courier_actuals` reads only orders a book can touch: posted in its period, or with a
  return posted there (the estimate of such a return is still skipped for the actual); a
  `presence` mode keeps the all-history "courier actuals exist" answer for configured lines and
  COURIER_PARTIAL. Regression test (fails without the return clause).
- `book.Lookups`: FX rates, labels, fulfilment / return profiles, payment-fee rules and active
  stores are read once per request and shared by compare / trends / mix / per-store close books;
  order cost lines are read once per book (were read twice). Outputs on the real store identical
  (13 report endpoints); compare / trends 42 -> 39 statements; audit worst case (fee rule + a
  closed month, one month) 23 s -> 2.2 s on the 20k-order test workspace.

## 2026-12-18 — WP-34 Missing data panel (owner approved)

- "Missing data" button on the SCR-130 bar opens a dialog with tabs COGS · Courier · Payment
  fees · Other, for the bar's own scope and period. New read endpoint
  `GET /data-quality/items?kind=cogs|courier|payment_fees` (one order-grain book; first 500
  rows, `total` = full count). COGS tab: products sold without a cost, "Download as cost CSV"
  (sku, receipt_date = first sale day, blank unit_cost) and the existing cost import (compact).
  Courier tab: orders whose shipping / return cost is estimated or not counted, with the
  existing courier invoice import. Payment fees: estimated orders (actuals come from payouts).
  Other: remaining checks with Fix links. Uploads only for costing.write users; no new storage.
- New bar check `COURIER_PARTIAL` ("Orders without courier charges").
- Fix: a payment-fee rule with no shipping profile and no courier charge flagged every order
  COURIER_PARTIAL ("Some orders without courier charges"); the flag now needs courier actuals
  to exist (regression test). Spec / plan: docs/superpowers/{specs,plans}/2026-12-18-missing-data-panel*.

## 2026-12-18 — WP-02 / WP-33 UI/UX pass across all screens (owner request)

- Shared: Panel toolbars bottom-align (labelled fields + buttons); DataTable name column keeps
  a 12 rem minimum (table scrolls instead of squeezing); `Text breakAll` for URLs / ids;
  `ConfirmDelete label`; one `utils/channel` label map (no raw `tiktok_shop` codes); page footer
  no longer shows feature ids; top bar fits 375 px (workspace name icon-only on phones).
- Five parallel audits (profit, costs, inventory/customers/channels, B2B/exceptions,
  reports/settings/auth/shell) fixed: export buttons wrap as a pair, mixed label/button rows,
  missing loading / error / retry states, destructive actions now confirm (PO cancel, disconnect,
  cycle / batch / expense / price-list / draft delete), internal codes and jargon in copy
  (STALE, enum values, permission codes, SYNTH placeholders), raw wire amounts, duplicated
  headings (Users, Account settings, login "Sign in"), per-button busy state on store cards,
  window.prompt -> Dialog for privacy requests.
- Product performance defaults to 20 rows per page (20 / 50 / 100 / 200).
- Missing data COGS tab also lists hidden / merged products and unmapped lines ("not in the
  data-quality count") so every COGS_MISSING figure flag is explained.
- Left for later (reported by the audits): Field hint height in bottom-aligned rows, a shared
  reason dialog to replace remaining window.prompt (B2B posting), store-timezone source for
  feed / import times, register names as screen descriptions, chart axes.

## 2026-12-18 — Map unmatched SKUs to products (owner request)

- `POST /products/sku-map {store_id, channel_sku, variant_id}` (costing.write, audited
  `sku.mapped`): adds a manual cost.sku_map row (valid from 1970) and replays the store's
  raw Shopify orders carrying that SKU (ledger revision cause `replay`; closed months post the
  difference to the first open month via the writer, REQ-174). 409 `SKU_ALREADY_MAPPED`.
- Missing data COGS tab lists unmatched SKUs per store and SKU with a product picker and Map.
- Owner data (local): the 3 hidden subscription-plan variants were merged into their real
  products; `Appstle_subscription_PKC2` -> PKC2 (97 orders) and `Appstle_subscription_PTSFRRL`
  -> PTSFRRL (36 orders) mapped. Left: 8 custom line items, PrimeEasy (hidden, 2 units).
- CI: the API job skips the web-lint hook (no Node there); the web job runs `npm run lint`.

## 2026-12-18 — Shopify Payments fees from order transactions (owner request; WP-35)

- The order sync now reads `transactions { fees }` (read_orders only); the raw order keeps fee id,
  type, amount and tax. Normalize writes each successful transaction's fee to `ledger.fee_event`
  (`SHOPIFY_PAYMENTS_FEE` on the `payment_fee` line; other fee types keep their own code ->
  Unclassified); an order with an actual fee no longer gets the rule estimate (CALC-022/105).
- A first attempt through `shopifyPaymentsAccount.balanceTransactions` was removed: it needs
  `read_shopify_payments_accounts`, which the store's app does not get (payouts scope alone is
  denied), and two fee sources would double-count. Payout bridge stays open (DISC-11).
- Live UK store: actual fee 1.5% + GBP 0.25 vs the 1.7% + 0.25 rule. PayPal stays estimated
  (CON-07). Orders older than the 60-day sync window keep their estimate.

## 2026-12-19 — Audit (4 parallel reviewers) and fixes

- Correctness:
  - Late actual payment fee vs a closed month (REQ-174): the closed month keeps its estimate; the
    posting month gets the actual plus a reversal of that estimate (profit/repo/fees.py,
    `add_late_fee_reversals`; `has_actual_payment_fee` ignores fees recorded after the close).
  - SKU map replay only rewrites orders that still have an unmatched line and were written from
    their latest raw version (a newer raw version and its refunds are left to normalize).
  - `sync?full=true` keeps the cursor and reads `created_at` window OR `updated_at` since cursor
    (flag cleared on success), so changes to older orders are not skipped.
  - A fee is written only once its order is in the ledger; fee ids already stored (or repeated
    on another transaction of the order) are skipped.
  - COURIER_PARTIAL uses each store's own courier presence (not other stores in view).
  - Mapped SKU is matched exactly (not trimmed); blank SKU -> 400.
- Performance: the fee step reads stored fee ids once (no 4 queries per known fee per sync);
  SKU replay narrows to affected orders.
- Security / web: CSV exports neutralise formula cells (leading apostrophe; the cost import
  strips it again and still refuses formulas); Missing data CSV skips merged rows and strips
  formula characters from titles; fee ids length-checked at raw write; accessible names contain
  the visible label (Summary, Claims, Purchase orders); Missing data shows loading on reload,
  cannot map a row twice, labels rows without SKU.
- Owner decisions 2026-12-19: PayPal fees stay estimated; the Shopify Payments fee rule is now
  1.5% + GBP 0.25 (actual observed rate; applies to all still-estimated prepaid orders incl.
  PayPal); read_all_orders requested - when granted, a first or `full=true` sync reads all order
  history (`created_at:>=2006-01-01`). Unmapped Shopify locations: TheFbaPrep UK, Uk Warehouse,
  Orange Connex Australia, "Carlton House, Aylmer Road" (owner to decide).
- Migration `0036_sync_job_index`: `ing.sync_job (connector_id, queued_at DESC)` for the
  scheduler's latest-job lookup (`ing.due_sync_connectors` scanned every job per connector:
  4.6 s -> 0.27 s at 51k jobs; the scheduler tests timed out on the long-lived test DB).

## 2026-12-19 — Stock from active listings; pagination on long lists (owner decisions)

- Shopify locations mapped (owner): TheFbaPrep UK (3pl) and Uk Warehouse (other) count stock;
  Orange Connex Australia and "Carlton House, Aylmer Road" are "not stock".
- Several Shopify listings share a SKU (copies, drafts, archived sale listings, tests), each with
  its own count. Stock now sums ACTIVE listings per SKU only (matched by variant id, else SKU);
  today's stale snapshots from the old one-listing pick are zeroed. Local store: 0 unmatched
  items, 364 inactive listings ignored (e.g. P24C2D2 at Uk Warehouse 67 = 57 + 10).
- DataTable pages lists longer than 20 rows (20 / 50 / 100); Order items (server paging, default
  20) and Product performance (own pager) offer the same sizes.
- Custom order items (no product, no SKU): the line sync now reads the item name (kept only for
  lines without a variant) and keys the line by it, so one SKU map covers every order with that
  code and a name equal to an existing SKU (e.g. WFS02) matches; lines keyed by line id are
  re-keyed once their raw carries the name.
- Console / network sweep of every page by 4 agents: no console errors or warnings, no 4xx/5xx.
  Fixed: Account settings Periods / Privacy / History cancel their load on unmount (stale-response
  race); Alerts loads its list once after the on-open check; Summary and Parallel run use the
  shell's store list. Kept: cost pages' own /stores (they label inactive stores).
- Shopify client retries a transient SHOPIFY_UNAVAILABLE (network / 5xx) like throttling (3
  retries, backoff): one blip among ~1,700 full-sync requests no longer aborts the sync.
- Migration `0037_raw_latest_index`: `ing.raw_payload (object_type, connector_id, external_id,
  received_at DESC)` for "latest raw version per object" reads (normalize, location lists, the
  data-quality bar). Every sync stores a new version of each inventory level; without it these
  reads sorted every version (test DB: 2.47 s -> 0.01 s; the location-mapping test timed out).

## 2026-12-20 — header Feedback button (mailto)

- Top bar gets a "Send feedback" icon button (WP-02 shell) that opens the user's mail client with
  the address from `VITE_FEEDBACK_EMAIL` (build-time, `web/.env.example`), subject
  `RCI feedback · <screen>` and the page path / screen id prefilled (`web/src/utils/feedback`).
  Hidden when the variable is empty. Chosen over an in-app inbox or SMTP sender: no secret, no
  table; the app has no mail sender yet (`NullEmailSender`).

## 2026-12-20 — server deployment files (office WSL server)

- `deploy/`: `api.Dockerfile` (uv, Python 3.12, one image for uvicorn x2 and the sync worker,
  non-root, `/app/.tmp` secrets volume), `web.Dockerfile` (Vite build served by Caddy on :80,
  `/api` proxied to `api:8000`, `Caddyfile.web`), `docker-compose.server.yml` (postgres 16, redis
  7, one-shot `migrate`, api, worker, web; Postgres/Redis without host ports; web on the external
  `edge` network for the shared edge Caddy) and `server.env.example`; root `.dockerignore`.
- Runbook `docs/runbooks/server-wsl.md`: topology, DNS, data move by `pg_dump`/`pg_restore`
  (create `app_rw` before restore), secrets volume copy, smoke test, edge Caddy site block,
  updates, backup plan, known limits (`RCI_ENV=local` only: secrets adapters are local-only).
- Verified locally: `compose config` ok, both images build (api 511 MB, web 93 MB), the full stack
  starts from scratch, `migrate` reaches `0037_raw_latest_index`, `/api/v1/healthz` and the SPA
  answer through the web container; torn down afterwards.
- Server fixes applied by hand the same day (support desk unreachable over Tailscale): removed the
  self-IP Tailscale route `192.168.1.18/32`; Cloudflare WARP set to DNS-only so Tailscale no
  longer runs inside the WARP tunnel (1360-byte packets exceeded its 1300 MTU).
- Pipeline files: `scripts/deploy.sh` (pull-based: fetch origin/main, reset, compose build/up,
  health gate on `/api/v1/healthz` 90 s, rollback to the previous commit on failure, failed sha
  remembered in `.tmp/deploy-failed-sha`, image/builder prune), `scripts/backup.sh` (nightly
  `pg_dump -Fc` + secrets volume tarball to `/mnt/c/Backups/rci`, 14 days), systemd units
  `deploy/rci-deploy.{service,timer}` (every 2 min, same pattern as the support desk) and
  `deploy/rci-backup.{service,timer}` (02:00); `.gitattributes` forces LF for server files.
  Tested locally in a throwaway clone with a bare origin: idle run exits 0 silently, forced deploy
  healthy in 2.5 min, a deliberately broken commit rolled back to the healthy one in 2.7 min;
  backup produced a 103-table dump and the secrets tarball. The failed-sha guard was verified
  without Docker in a tiny bare-repo fixture: marker == origin/main exits 0 silently in under a
  second, `FORCE=1` bypasses it, no marker proceeds to the normal path.

## 2026-12-21 — first server deployment (office WSL)
- Phase A/B run over SSH: clone of `main` to `~/rci`, `edge` network, `server.env`, Postgres up with
  `app_rw`, local database dumped and restored (103 tables, alembic 0037), images built, stack
  healthy through the web container in 68 s. Secrets, timers (sudo), DNS and the support-desk edge
  change are owner steps; see STATUS.md.
- Later the same day: secrets copied into the api volume, `RCI_LOCAL_PASSWORD_LOGIN=true` for the
  pilot (invitees cannot enrol TOTP yet), systemd timers enabled, DuckDNS record set, support-desk
  edge change merged (1defe86) and deployed by its own timer; certificate obtained and
  `https://rama-rci.duckdns.org` answers healthz and the SPA with a verified chain.

## 2026-12-21 — register IDs hidden in production builds (WP-02)
- `SHOW_REGISTER_IDS = import.meta.env.DEV` in `web/src/config/nav.ts`: module tags (M02), release
  chips (R1), `SCR-xxx` in the command palette and the "Screen contract" button render only in dev
  and test builds. `npm run build` drops them (bundle no longer contains "Screen contract"). The
  lineage drawer keeps its CALC ids. Owner request after the first server login.

## 2026-12-21 — screen search removed (WP-02)
- Owner request: the "Search screens" (Ctrl K) button, the sidebar "All screens" button and the
  `CommandPalette` organism are deleted; `SEARCHABLE` stays as the route-coverage list used by tests.

## 2026-12-21 — remove a person from one workspace (WP-03, REQ-006)
- `DELETE /api/v1/users/{id}/membership` (users.manage) deletes the person's `ws.permission_scope`
  rows for the selected workspace and audits `user.membership_removed`; the account, its password
  and other workspaces are untouched, and a new invitation restores access (accept keeps the
  credential). Guards: 403 `SELF_REMOVAL_FORBIDDEN`, 403 `LAST_ADMIN_REQUIRED`, 404 unknown.
  Deactivate stays the account-wide switch. Users page gets a "Remove from workspace" button and
  the notice now explains the two actions. No migration: membership is derived from grants.

## 2026-12-22 — SCR-138 marketplace uploads (WP-23, F-J06, REQ-186; CC-001 item 1)
- Owner decision (chat, 2026-12-22): build the mockup's "Amazon / Walmart uploads" screen. Register:
  `SCR-138` added (`/channels/uploads`, domain J, finance) and linked to F-J06; CC-001 item 1 decided.
- API `/api/v1/marketplace-uploads` (templates, validate_only -> commit, batches, undo, fee coverage,
  settlement reconciliation). Facts flow through the raw-first ledger writer against an existing
  Amazon or Walmart `ws.store` (hidden per-store manual connector), so uploaded orders, refunds and
  fees appear in P&L and the channel view without any reporting change. Migration
  `0038_marketplace_uploads` (ing.upload_batch, ing.upload_record, ing.settlement, ing.fee_coverage;
  additive, RLS). Row limits 3 MB / 5,000; currency must equal the store currency; closed months
  refused; identical rows skipped, changed rows under an existing id -> IMPORT_CONFLICT; undo =
  compensating facts (orders restated as undone, fee reversals, negated refunds) + audit; fee uploads
  and undos supersede fee-coverage attestations. The `ads` column and Advertising fees become ad spend
  (`spend_source=settlement`, one hidden ad account per store) because the fee taxonomy has no
  Advertising line; `cogs` is validated but not written (COGS stays in Products & COGS). Known limits:
  shared writer stores `fulfillment_channel='SHOPIFY'`; fee line `shipping` lands in Other fees.
- Web page `/channels/uploads` (Channels group): upload form, review before import, import history
  with fee-coverage and admin-only undo dialogs, settlement reconciliation. Tests REQ-186 on both
  sides; runbook `docs/runbooks/marketplace-uploads.md`.
- Built by two builder agents, reviewed by a third (full pytest 703 passed, web 301 passed); the
  reviewer's three P1s (cross-context writes in the ingestion repo, hard-coded INR copy, hard-coded
  timezone) fixed before commit.

## 2026-12-22 — calculation audit (all implemented CALCs)
- Four auditor agents + one adversarial verifier compared every implemented calculation with the
  register, golden vectors, `reference_calcs.py` and the mockup's behaviour. 35 findings, all
  confirmed: 2 P0 (CALC-013 / CALC-091: an expense whose currency has no FX rate is silently dropped
  from net profit instead of null + FX_MISSING), 11 P1, 22 P2. Report: `docs/qa/calc_audit_2026-12-22.md`.
  Fixes are tracked there and in STATUS; none applied in this commit.

## 2026-12-22 — every time shows its timezone (WP-02, owner request)
- `<When>` now renders `22 Dec 2026, 10:30 IST` (en-IN, 24-hour, `timeZoneName: short`; GMT offset
  where no abbreviation exists, e.g. `GMT-6`); the raw ISO value and IANA zone stay in the title.
  All 37 usages change at once; no page edits. One fee-mapping test expectation updated.

## 2026-12-22 — "Report bug" button in the top bar (WP-02, owner request)
- The header's hidden feedback icon becomes a visible ghost button "Report bug" (Lucide `Bug`), still
  a `mailto:` to `VITE_FEEDBACK_EMAIL` with subject `RCI bug report · <screen>` and page/screen
  prefilled; hidden when the address is empty. The address is set in the server's `deploy/server.env`
  (build arg), so the button appears with the next server build.

## 2026-12-24 — "Report bug" opens Gmail compose (WP-02, owner request)
- The `mailto:` link went to the OS mail handler, which on the office PCs is not Gmail. `feedbackHref`
  now returns a Gmail compose URL (`mail.google.com/mail/?view=cm&fs=1&to=&su=&body=`) and the button
  opens it in a new tab (`window.open`, `noopener`). Same address, subject and body as before.

## 2026-12-22 — calculation audit fixes (P0 / P1 of `docs/qa/calc_audit_2026-12-22.md`)
- CALC-013 / CALC-091 (P0, WP-10): `add_expenses` no longer drops an indirect or variable expense
  whose currency has no FX rate; the cell stays with `FX_MISSING`, so expenses / net profit are
  null on the wire and the status is incomplete (REQ-036 tests in `test_expense_allocation_fx.py`).
- CALC-016 (WP-08): ASP (net sales ex tax / non-refunded units) on `/profit/*` metrics, in the
  lineage drawer (`/explain/asp`, count operands travel as `count`) and the Overview popover.
- CALC-083 / CALC-103 / CALC-027 (WP-11 / WP-31 / WP-25): `ltv.brand_repeat_rate` and
  `receivables.commission` back GV-123 and GV-116 (both used by the services); the settlement
  bridge is RECONCILED only on an exact match (default tolerance 0). Golden run: 139 in scope,
  GV-123 replayed (31 strict xfails remain, each naming its WP).
- CALC-099 / CALC-102 / CALC-098 (WP-31): foreign-currency receipts need an explicit `fx_rate`
  (422 `FX_RATE_REQUIRED`); the e-way-bill threshold is compared in INR (`grand_total x fx_rate`);
  receivables aging, receipt reversals and compliance reminders default `as_of` to today in the
  B2B store's timezone (new `business_timezone` reads in the b2b and tax repos).
- CALC-096 (WP-31): migration `0039_b2b_return_condition` appends `return_condition` to
  `b2b.v_posted_sales_fact`; sellable credit-note returns restore COGS in the profit book exactly as
  SCR-127 performance does (test asserts both surfaces move by the same amount).
- CALC-063 (WP-15): `test_inventory_planner_economics` covers the planner money columns and the
  COGS-missing case (`totals.unknown_value`).
- Deferred / recorded: CALC-079 ads GST term (WP-37, no setting exists), CALC-027 not wired to a
  settlement read (WP-25). See STATUS.md "Pending work".

## 2026-12-25 — SCR-138 accepts Amazon's native All Orders report (WP-23, REQ-186, owner request)
- `uploads.read_file` detects the Amazon flat-file header and maps it onto the orders template
  (`ingestion/domain/amazon_report.py`, kept apart so `uploads.py` stays under the 600-line guard): shipped lines only, `line_id` = sku, purchase date in the store timezone,
  sales incl. buyer-paid shipping, promotions ex tax pro rata, costs blank, `fees_complete` = no.
  Optional `account` on the upload body narrows a multi-account export (one account = one store);
  the page shows an *Account value* field for Amazon orders. Notes return as warnings. Buyer and
  address columns are never read. Tests: 3 domain, 1 API, 1 web.

## 2026-12-26 — SCR-138 accepts Amazon's monthly transaction report for every type (WP-23, REQ-186)
- `ingestion/domain/amazon_transaction.py`: the Date Range transaction download (preamble +
  settlement lines) maps to orders (order x SKU, split lines summed, facilitator tax netted),
  refunds (returned_quantity 0), fees (per-line selling / FBA / other fees, store-level advertising,
  FBA inventory, voucher and adjustment lines) and settlements (transfers). Currency from the
  preamble, dates UTC → store timezone, prepared rows numbered per batch.
- Fees template: `order_id` / `line_id` may be blank together (store-level fee); the link check
  skips those rows; `reference` shows the fee id. Tests: 3 domain, 1 API; runbook table.
- Follow-up (owner upload 2026-12-26): a multi-SKU order whose lines posted on different days
  failed "Every line of the same order must have the same order date"; every line now takes the
  order's earliest posted day (the template keeps one date per order). Domain test extended.
- Follow-up 2: refund and fee rows of a marketplace report whose order is not imported (an
  earlier month's order) are skipped with a warning (preview status `skipped`) instead of failing
  the file; template files keep the `IMPORT_LINK` error. API test extended; runbook.

## 2026-12-28 — CC-002: B2B for VAT_SELLER entities, design and plan (WP-31, WP-32)
- Owner asked to bring the UK dealer invoice sheet (GB entity, GBP) into RCI. The B2B module is
  Indian-GST only, so the path is a change-control item: design
  `docs/superpowers/specs/2026-12-28-b2b-vat-seller-design.md`, plan
  `docs/superpowers/plans/2026-12-28-b2b-vat-seller.md` (4 PRs), CC-002, DECISIONS entry.
  No code yet; tax treatment UNVERIFIED until accountant sign-off.

## 2026-12-28 — CC-002 PR 1: tax regime per entity, VAT rate master, VAT documents (WP-31, REQ-106..108, REQ-113, REQ-180)
- Migration `0040_b2b_vat_seller`: `tax.entity_setting.tax_regime` (canonical enum, default
  GST_SELLER) and `vat_number`; `tax.vat_rate` (entity x code, effective dates, maker != checker,
  no overlap); `vat` / `vat_total` / `freight_vat` / `tax_code` / `vat_rate_id` on B2B documents
  (CHECKs keep GST heads 0 on a `vat` document and VAT 0 on GST documents); `hsn` and
  `supplier_state_code` nullable for VAT; `b2b.v_posted_sales_fact` gains `vat` and a country
  `region_key` for VAT documents. Downgrade re-tightens the CHECKs when no VAT document exists.
- `tax.domain.gst.tax_split` (4 buckets), `VatRate` / `resolve_vat_rate` (exact code, never a
  default); `DocTotals.vat_total`; routes `POST /tax/vat-rates`, `/approve`, `GET /tax/masters`
  lists `vat_rates`; entity settings accept `tax_regime` and `vat_number`.
- `b2b.service.invoices._context` branches on the entity regime (store currency, `supply_type`
  `vat`, no state / place of supply / export mode); lines take `tax_code` (422 `TAX_CODE_REQUIRED`)
  or `hsn`; approval and posting resolve the VAT rate (422 `VAT_RATE_MISSING`, 409
  `TAX_RATE_CHANGED` on `vat_rate_id`); credit notes reverse VAT; customers carry `currency`
  (credit limit in that currency) and `vat_number`. Compliance flags skip non-GST entities.
- Tests: `api/tests/b2b/test_b2b_vat.py` (REQ-113, REQ-107/180, REQ-108, REQ-106),
  `test_invariant_vat_document_foots`; downgrade / upgrade run on the test database.

## 2026-12-28 — CC-002 PR 2: profit and receivables in the document's base currency (WP-31, WP-32, REQ-110, REQ-112)
- Migration `0041_b2b_base_currency`: `b2b.v_posted_sales_fact.base_currency` (INR for GST
  entities, the document currency for `supply_type = 'vat'`); view-only, downgrade keeps it.
- `profit.repo.b2b.b2b_aggregates` groups by `base_currency`, tax includes `vat`, COGS batches
  match that currency; `book.add_b2b` converts from it (CALC-026 lineage), never "INR" by name.
- Sales performance: one row per group x base currency (`currency` on each row; the top-level
  `currency` is null when they differ). Receivables: `base_currency` / `outstanding_base` per
  invoice and customer (`outstanding_inr` kept as an alias until PR 3), totals `by_currency`
  with the INR totals still at the top level, 194Q TDS expected only for GST entities; a receipt
  defaults to the customer's currency and `fx_rate` is the rate to the entity's base currency
  (`b2b.service.common.base_currency`).
- Tests: `test_vat_invoice_in_gbp_profit_without_inr_round_trip` (REQ-112),
  `test_vat_receivable_receipt_in_gbp` (REQ-110); b2b + profit + golden + architecture +
  error codes 281 passed.

## 2026-12-28 — CC-002 PR 3: web by regime (WP-31, WP-32, REQ-106, REQ-107, REQ-110, REQ-113)
- Tax masters (SCR-128): every entity listed with a Tax regime select and VAT number; GST fields
  only for GST entities; new "VAT rates" panel (table, propose, maker != checker approve via
  `/tax/vat-rates`); HSN and LUT panels only when a GST entity exists.
- Invoice entry (SCR-123): the customer's entity regime drives the form. VAT entity: no Place of
  supply / Supply, read-only "Invoice currency" (store currency), "Lines (prices before VAT)",
  line "Tax code" (default STD) sent as `tax_code` without `hsn`, `place_of_supply` and
  `export_mode` null.
- Invoices (SCR-124): money columns in the document currency; one Tax column (VAT / IGST /
  CGST + SGST); detail "HSN / tax code", "Tax rate"; compliance-reference form hidden for VAT
  documents; rate-missing notice by regime.
- Customers (SCR-122): Currency select (default = entity base currency), VAT number for VAT
  entities, GST fields hidden there; credit limit, billed and price lists in that currency.
- Collections (SCR-125): aging, available credit and FX difference in each customer's
  `base_currency`; one Total row and summary figure per currency (`by_currency`); the receipt
  form defaults to the customer's currency and asks "Rate to <base>" only when they differ.
  TDS figures stay INR (194Q, GST entities only).
- Sales performance (SCR-127): rows in their base currency; currency shown per row when mixed.
- API: `/b2b/lookups` entities add `b2b_currency`.
- Tests: `npx vitest run src/pages/b2b` 7 files, 25 passed (new: TaxMasters CC-002,
  InvoiceEntry REQ-107 VAT, Customers CC-002, Collections REQ-110 CC-002); `tsc -b`, `eslint`
  clean; `pytest api/tests/b2b api/tests/architecture` 60 passed; ruff clean.

## 2026-12-28 — CC-002 PR 4: UK dealer sheet import (WP-31, REQ-109, REQ-182)
- `b2b/domain/dealer_sheet.py` (pure): detects the owner's sheet by header and converts it to
  template rows: invoice number and date carried down, `d/m/yyyy` and `dd-mm-yyyy` dates,
  `Shipping Charges` / `Freight Charges` rows -> `freight_charged` (error before the first
  product row or with a price), `Total` vs price x quantity (`TOTAL_MISMATCH` beyond 0.01),
  currency = entity store currency (`IMPORT_CURRENCY`), dealer name -> customer of the chosen
  entity (`UNKNOWN_CUSTOMER` naming the dealer), `external_ref_type = legacy_invoice`.
- `service/imports.py`: `_read` (template or sheet) + `parse(..., defaults)`; template gains an
  optional `tax_code` column (blank `hsn` allowed with it); `warehouse_code` / `tax_code`
  defaults fill blanks; customers narrowed to `legal_entity_id` when given. `ImportBody` adds
  `legal_entity_id`, `warehouse_code`, `tax_code`. Error codes `TOTAL_MISMATCH`,
  `IMPORT_DEFAULTS_REQUIRED`. `/b2b/lookups` entities add `b2b_timezone`.
- Import page: Selling entity for invoice files too; Warehouse and Tax code controls for a VAT
  entity; history times in the entity's B2B store timezone; sheet note in the footer.
- Runbook `docs/runbooks/b2b-dealer-sheet.md` (owner setup, mapping table, UNVERIFIED assumptions).
- Tests: `api/tests/b2b/test_dealer_sheet.py` (10), `test_dealer_sheet_imports_drafts_for_gb_entity`,
  `test_import_template_vat_lines` (REQ-109); b2b + architecture + error codes 76 passed; web
  `src/pages/b2b` 26 passed; ruff, tsc, eslint, register, 155/155 vectors, cassette scan clean.

## 2026-12-28 — Connectors screen 500 after a marketplace upload (WP-23, WP-04, REQ-186)
- `ingestion/repo/connectors.py`: the store's hidden upload row (`config.manual_marketplace_upload`,
  no `shop_domain`) is excluded from `list_permitted` and `get`, like the manual ad-spend row.
  `GET /connectors/shopify` answered 500 (`KeyError: 'shop_domain'`) on the office server once the
  Amazon UK store had an upload. Test `test_hidden_upload_connector_is_not_a_shopify_connection`.


## 2027-01-02 — B2B edge-case fixes after the 3-reviewer / 3-verifier sweep (WP-31, REQ-107..113, REQ-180)
Server (8): a later VAT rate supersedes the open-ended one (`tax/repo/vat_rates.close_open`,
`supersedes` in the response; `effective_to < effective_from` -> 400); receipt `fx_rate` 0 -> 400
(was a 500 from the CHECK); one regime predicate `common.b2b_regime` (GST_SELLER | VAT_SELLER, else
422 `REGIME_MISMATCH`) used by invoices, base currency and receivables; s.194Q TDS and quarter
certificates refused on non-GST entities (400); a credit note's tax heads never exceed what the
invoice line still carries and the completing note takes exactly the rest (`repo/credit_notes.
invoice_lines` now returns per-head credited sums); import: blank `list_price` is a row error
(no silent zero line), a second date or reference under one `invoice_key` is `MIXED_INVOICE`, and
validation applies every create_draft rule (tax code only on VAT entities and required there,
place of supply, 200-line cap, `B2B_STORE_MISSING` / `SUPPLIER_STATE_MISSING` per entity) so a clean
validate is never followed by a failing commit. `active_codes` now returns customer rows.
Web (7): Collections never prefills a rate of 1 for another currency, omits `fx_rate` when the
currency is the base, sends cleared TDS / bank charges as `0`, hides TDS for a VAT entity; credit
note Post uses the note's own entity series (`legal_entity_id` on `list_notes`); INR export sends
`fx_rate: null`; a VAT entity without a B2B store gets a notice and no customer / price-list form
(no INR fallback); the import always sends the chosen entity with the file.
Runbook `b2b-dealer-sheet.md`: how to change the rate later.
Tests: `test_b2b_vat.py` (+3: other regimes refused, CN rounding, import == commit; master and
receipt tests extended) — b2b + architecture 75 passed, error codes 4 passed; web `src/pages/b2b`
30 passed (+4); ruff, tsc, eslint, register, 155/155 vectors, cassette scan clean. mypy NOT RUN.

## 2027-01-02 — November audit: app-side gaps (branch `wp-08/nov-audit-app-gaps`)
Profit (CALC-005, CALC-009, REQ-031): a free (zero-priced) line that Shopify later took off the
order (`FREE_ITEM_REMOVAL`, the Appstle subscription placeholder) no longer counts as a shipped
unit: `SHIPPED_QTY` in `profit/repo/read.py` subtracts the removed units in `line_aggregates` and
`order_cost_lines`, so units, ASP, COGS and per-item cost estimates leave them out and a line with
nothing shipped is not a missing cost. Live Nov 2026: 449 phantom units (324 KokoCarb + 125
FluoRid placeholders) and about 3,990 GBP of phantom COGS. The refund rows stay in the ledger.
Ledger: `fulfillment_channel` is `SHOPIFY` / `B2B` by channel and NULL otherwise (was `SHOPIFY`
for every channel, incl. Amazon uploads).
Uploads (REQ-186): refunds template gets the optional `return_condition` column (SELLABLE default
when units > 0, UNSELLABLE, PENDING); only SELLABLE allows `cogs_reversal`. The Amazon
transaction report now carries the refunded quantity as `returned_quantity` with `PENDING`
(counted as returned, no COGS restoration) instead of 0. Runbook and UI guide updated.
Not fixable in code: `ship_country` is null on every order — Shopify address is Level 2 (not
requested, DISC-10) and the Amazon transaction report has no country column; Amazon Ads spend
from settlement rows lands on settlement days (by design).
Tests: `test_free_item_removal.py` (+1 units/COGS), `test_uploads_domain.py` (return_condition
rules, PENDING from the report), `test_marketplace_uploads.py` (fulfilment NULL) — profit +
ingestion + ledger + architecture 312 passed; ruff, register, 155/155 vectors, cassette scan,
tsc, eslint, vitest MarketplaceUploads 6 passed. mypy NOT RUN.

## 2027-01-02 — Shopify ingestion fixes from the issue hunt (branch `wp-12/shopify-ingestion-fixes`)
Ledger (CALC-004): `insert_refund` checks for an existing row with `IS NOT DISTINCT FROM` on the
line id; the UNIQUE key treated NULL line ids as distinct, so every re-write of an order inserted
its order-level (shipping) refund row again (live Nov 2026: 4 ids doubled, refunded shipping
130.30 vs 65.15). Existing duplicate rows on the server are not removed by this change
(`refund_event_no_change` trigger; needs an owner-approved data fix).
Ledger (REQ-174): a closed-month order read from a newer raw now records that raw on its header
(own revision, lines still frozen), so normalize reports it unchanged next run instead of
re-mapping and re-posting it every time.
Shopify mapper (REQ-123): LineItem `currentQuantity` requested and kept at raw-write; removed
units (ordered - current - refunded) leave qty, price and the line's discount share
(`LINE_UNITS_REMOVED`); refunds beyond the 5-per-order cap flag `REFUND_TOTAL_MISMATCH` (then
removed units are not inferred), 10 transactions flag `TRANSACTIONS_AT_CAP`, a refund without a
date is skipped with `REFUND_DATE_MISSING` instead of crashing the whole normalize
(AttributeError now also caught). Contract note in `integration/connector_contracts.md` CON-05.
Not in this PR: the discount basis still mixes `currentTotalDiscountsSet` (after returns) with
line discounts on ordered units (`DISCOUNT_RESTATED` zeroes a negative remainder).
Tests: `test_shopify_normalize.py` (+1 pure mapper, +1 closed-month normalize) — ingestion +
ledger + period close + architecture 225 passed; ruff, register, 155/155 vectors, cassette scan
clean. mypy NOT RUN.

## 2027-01-02 — Profit engine fixes from the issue hunt (branch `wp-08/profit-engine-fixes`)
Migration `0042_profit_fixes` (additive): `ledger.order_header.payment_gateway` and
`cost.payment_fee_rule.gateway` (lower-case code, 1..60 chars), a backfill of the header column
from the first SUCCESS transaction of each order's raw payload, and `b2b.v_posted_sales_fact`
redefined so a `cancelled` invoice counts only when it was posted first (P1, REQ-107: a draft
cancelled before posting never was a sale). Downgrade restores the 0041 view; columns stay.
Profit (P2, CALC-096): store-level refund and revenue fields that no product line could take
(order-level refunds, order-level promo) now land on the "Unallocated (account level)" products
row instead of vanishing from the products report. (P4, CALC-059): MER is `null` without D2C
sales, never a ratio on 0. (P10, CALC-022): a B2B cost batch in another currency is converted at
the document day (with `fx_rate_ids` lineage) instead of being ignored as `COGS_MISSING`.
(P8): the refunds report reads every row (the 2000-row cap hid refunds from the totals) and its
units sold exclude free placeholder units, like the rest of the book.
(P6, REQ-035, CALC-105): payment-fee rules can name a gateway code; the estimate picks
store > gateway > payment type > latest start, so a PayPal rule no longer applies to Shopify
Payments orders. The gateway is captured at map time (`gateway_of`) and stored on the header.
Not in this PR: courier actuals that arrive after a month is closed still re-price that month
(P3); the fix mirrors the late-fee pattern (exclude late charges from the closed month, post the
actual - estimate delta in the first open month) and gets its own PR. No new flag when rules
exist but none matches a gateway (the general rule still applies).
Tests: `test_profit_domain.py` (+3), `test_b2b_api.py` (+1), `test_b2b_vat.py` (+1),
`test_fulfilment_api.py` (gateway validation), `test_shopify_normalize.py` (gateway on the
header), `test_free_item_removal.py` (refunds units) — b2b + costing + ingestion + profit +
ledger + architecture 247 passed; web vitest PaymentFees 2 passed; ruff, tsc, eslint, register,
155/155 vectors, cassette scan clean; alembic upgrade head / downgrade -1 / upgrade head OK,
heads = 1 (`0042_profit_fixes`). mypy NOT RUN.

## 2027-01-02 — Marketplace upload fixes from the issue hunt (branch `wp-23/upload-fixes`)
Amazon transaction report (REQ-186): a line whose tax columns are all 0 on a VAT entity splits
VAT out of its amounts at the legal entity's approved STD rate (`tax.vat_rate`, CC-002;
CALC-113 VAT_SELLER) for orders and refunds, the All Orders report the same way; no approved
rate on that day -> tax stays 0 and the lines are named in the warnings; an entity without VAT
rates (India, GST per line) is unchanged (U1; live: 265/276 Amazon UK Nov orders booked tax 0).
Zone abbreviations (BST, PDT, IST, CET, ...) are read; an unknown one is read in the store
timezone and named (U2). Types ending in "refund" (A-to-z Guarantee, chargeback) are refunds of
their order, not store-level fees (U9). Store-level fee rows carry their settlement link so a
settlement's linked total reconciles to its deposit; line fees do not (the order row's total
nets them) (U6). A cell that is not an English-format number ("N/A", "1.234,56") refuses the
file naming line and column instead of reading as 0; thousands separators are accepted (U7).
Upload service: later lines of an order already imported (a month-boundary shipment in the next
monthly report) join that order - its order date, a SKU already imported becomes line `SKU|2`
("Later shipment of an imported line.") - instead of IMPORT_CONFLICT / "same order date"; the
period check uses the file's own posting day (U3). Advertising credits net against the month's
charges when the batch is booked (spend never negative; an excess credit at month end is
reported, not booked) instead of refusing the file (U5c; `Links.ad_days` removed).
Profit (CALC-077): `return_lines` nets reversed refunds, so undoing a refunds batch removes the
return-handling estimate (U4).
Not here: U10 (money-only Amazon refund with a quantity counts as a PENDING return; owner
decision); refunds of a `SKU|2` line reference line `SKU` in the cumulative-return check.
Tests: `test_uploads_domain.py` (+2), `test_marketplace_uploads.py` (+1, undo and transaction
tests extended) — ingestion + profit + ledger + b2b + architecture 381 passed (exit 0); ruff, register,
155/155 vectors, cassette scan clean; no migration. mypy NOT RUN.

## 2027-01-02 — Costing and alerts fixes from the issue hunt (branch `wp-09/costing-alerts-fixes`)
Costing (REQ-174, CALC-005): a bundle recompute retires and rewrites derived batches only after
the last closed month, so a component import no longer tries to delete a derived batch the
closed-month guard protects (C1); a COGS import or feed row that lands in a closed month and
equals the batch already there is "unchanged", not PERIOD_CLOSED - only a changed value is
refused (C3). Alerts (REQ-069, REQ-117): a run filtered by store, entity or channel resolves
"Condition cleared" only for the filtered stores; store-less alerts wait for an unfiltered run
(C2); AD_SPEND_MISSING and AD_SPEND_SPIKE use the rule's own `days` window, a cleared zero day
is "none", and COGS_MISSING / UNCLASSIFIED_FEE read their own windows instead of a shared 7 days
(C8). Profit (CALC-079): on a store x day where a settlement-fed account (marketplace uploads)
has spend, connector or manual rows of the same store and day are a memo, flag `AD_SPEND_MEMO`
("Ad spend from a second source excluded", info), never added on top (C4 / U8).
Tests: `api/tests/alerts/test_checks_domain.py` (new), `test_cost_import_gaps.py` (+1),
`test_exceptions_api.py` (scoped run), `test_marketplace_uploads.py` (+1 manual ad account) -
costing + moneyback + alerts + advertising + profit + architecture + marketplace uploads
214 passed + 1 failed (a wrong expectation in the new closed-month test: the fixture carries a GF batch at 1), test corrected, module re-run 21 passed; web vitest Flags 1/1, tsc, eslint; ruff, register, 155/155 vectors, cassette scan
clean; no migration. mypy NOT RUN.

## 2027-01-02 — Courier actuals matched after a close post to the open month (branch `wp-35/courier-late-actuals`)
Profit (REQ-174 x CALC-105, issue hunt P3): a courier charge matched to an order after that
order's month closed no longer re-prices the closed month. It posts on `ws.posted_day` (the
store's first open month, like a late payment fee): the closed month keeps the order's profile
estimate and its close hash, the posting month books the actual and reverses that estimate
(shipping; returns incl. the RTO leg) at the closed month's own day and FX, so the actual counts
once (`profit/repo/days.py` `COURIER_DAY`, `profit/service/fulfilment.py` `add_late_courier`).
The COURIER_PARTIAL data-quality flag is now close-aware: a store's orders without charges carry
it only when the store had actuals before their month closed, so a first courier file uploaded
after a close adds no flag (and no drift) to the closed month. Courier reads moved from
`profit/repo/read.py` to `profit/repo/courier.py` (module-size guard). No migration.
Tests: `api/tests/profit/test_period_close.py` (+1,
`test_courier_actuals_matched_after_the_close_post_to_the_open_month`: closed month unchanged,
drift false, open month shipping -7, flag on the open month only), `test_courier_api.py` presence
assertion updated - profit + ingestion + ledger + costing + architecture + b2b 449 passed, 1 failed (`test_sync_worker.py::test_scheduler_picks_only_due_connectors`: statement timeout on `ing.due_sync_connectors` under load, nothing this branch touches; the module alone re-run 11 passed); ruff,
register, 155/155 vectors, cassette scan clean. mypy NOT RUN.

## 2027-01-02 — Courier PR CI fix and live payment-fee rule (branch `wp-35/courier-late-actuals`)
CI on the courier branch failed once: `api/tests/reporting/test_data_quality.py::
test_payment_fee_rule_alone_does_not_flag_orders_without_courier_charges` builds an order-line
row by hand and lacked the `closed_at` column `order_cost_lines` now always emits (KeyError); the
hand-built row carries `closed_at: None`. No application change. Reporting data-quality module +
architecture 28 passed; ruff, ruff format clean.
Live server (owner approved in session, REQ-069): a second payment-fee rule on the Shopify UK
store, "Payment fee (Shopify Payments, UK cards) 2027", prepaid, any gateway, 1.5 % + 0.25 GBP,
from 2027-01-01, open-ended (`cost.payment_fee_rule`, created through `POST
/api/v1/payment-fee-rules`, revision 1). The 2020-01-17..2026-12-31 rule is untouched. Verified:
two rules listed; the January 2027 P&L for the store shows a payment-fees estimate again.
