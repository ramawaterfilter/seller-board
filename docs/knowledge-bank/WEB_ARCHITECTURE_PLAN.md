# Architecture plan: web (atomic layers + Tailwind) and API maintainability (draft, 2026-12-16)

Status: PROPOSED. Needs the owner's go-ahead before phase 1, because it adds two dev
dependencies (`tailwindcss`, `@tailwindcss/vite`). The owner requested Tailwind on 2026-12-16.
On approval, record it as a decision in `DECISIONS.md`.

Inputs studied:
- Atomic Design by Brad Frost, chapter 2: atoms → molecules → organisms → templates → pages.
  It is a mental model, not a linear process. Templates show content structure; pages are
  templates filled with real content, and test the system.
- `xDAnkit/system-design-journey`, `season-1/7.Frontend/1.The-Boilerplate`: 14 docs, 5 decision
  records, file templates, `scripts/check-structure.mjs`, a root agent rule and skill.
- unslop (heydamir, CC BY 4.0): design-quality audit and nine fix passes; adapted as
  `web/docs/visual-quality.md` (polish mode) and the guard's `visual-slop` rule (2026-12-16).
- Atlassian "Get started with AI": the design system is shipped as rules agents can read
  (skills, a styling standard) and lint can enforce.

## 1. Why change: audit of `web/src` today

| Problem | Evidence |
|---|---|
| Shared components exist but are bypassed | Pages use raw `<button>` 214×, `<input>` 169×, `<select>` 110×, `<table>` 83×. They use `components/ui` `Button` / `Input` / `Select` / `Table` 0 times. Styling relies on copied class strings (`"secondary-button"` 118×). |
| One global stylesheet | `design/app.css`: about 240 unscoped classes; no owner per class |
| Confusing folders | `pages/` mixes loose screens (`AccountSettings.tsx`, `Channels.tsx`, `Summary.tsx`, `Targets.tsx`, `Users.tsx`) with group folders. Settings is split between `pages/AccountSettings.tsx` and `pages/settings/`. `components/When.tsx` duplicates `components/ui/When.tsx`. |
| Several screens per file | `costs/CostTools.tsx` holds 4 screens (landed cost, bundles, import, refunds). `b2b/B2B.tsx` and `inventory/Inventory.tsx` hold several each. |
| Pages import pages | 16 imports of `pages/profit/format` and 7 of `pages/reports/Reports` from other pages |
| API clients loose at the root | `api.ts`, `profitApi.ts`, `costsApi.ts`, `xlsx.ts` sit next to `App.tsx`, routes and tests. 37 components call the API directly. |
| `App.tsx` does everything | 314 lines: session, workspace, permissions, and a 56-case `switch` that maps screens to components |
| No structure enforcement | Only the token test (no colour literals) and the vendor-name test exist |

Good and kept: 104 design tokens with dark, light and RAMA themes as pure token swaps; no
colour literals; Lucide icons only; `Money` / `When` render rules; register-driven `routes.ts`;
tests next to code; the axe test on every route.

## 2. What we adopt from the reference repo, and what we don't

| Reference repo | Here | Why |
|---|---|---|
| Five atomic layers, one-way imports (decision 0001) | **Adopt** | Lets an agent place new code without asking; stops reuse from eroding |
| Pages never import pages; one-page parts in `Parts/` (decision 0002) | **Adopt** | Fixes the `profit/format` and `reports/Reports` coupling |
| One service boundary: only `services/http` fetches, only `services/storage` touches `localStorage` (decision 0003) | **Adopt** | One place for CSRF, the error envelope, 401 handling and the workspace header |
| Folder per component, barrel `index.ts`, suffix naming | **Adopt, adapted** | `X.Component.tsx`, `X.Types.ts`, `X.Tests.tsx`, `index.ts`. No `X.Styles.module.css`, because styles are Tailwind classes inside the component. |
| Component registry doc, file templates, review checklist, agent skill | **Adopt** | The Atlassian lesson: the system is written down for agents |
| `check-structure` script | **Adopt as a Vitest guard** | No new tool; runs in `npm test` and CI |
| CSS Modules (decision 0004) | **Replace with Tailwind v4** | Owner decision. The repo's objection, "JSX fills with class strings", is answered by rule 3.3: pages get layout utilities only. |
| Redux Toolkit + redux-saga page slices | **Do not adopt** | Screens are server-read views. The existing `useApiGet` + URL filter state covers them. Adding 3 dependencies is unjustified (YAGNI). Revisit if two unrelated screens share client state. |
| Mocks-first data | **Do not adopt** | The API exists. Tests keep mocking at the http boundary. |
| i18n keys for every string | **Not now** | English only today. Revisit with the first second language. |

## 3. Target design

### 3.1 Folders (`web/src`)

```
src/
├── main.tsx
├── app/                 App.tsx (providers, session, workspace), Router.tsx (ROUTES → lazy page)
├── design/              tokens.css (foundations), themes/, tailwind.css (@theme mapping), app.css (legacy)
├── components/
│   ├── atoms/           Button, IconButton, Text, Heading, Badge, Input, Select, Checkbox, Textarea,
│   │                    Spinner, Skeleton, Money, When, Link, VisuallyHidden
│   ├── molecules/       Field (label + control + hint + error), SearchBox, ChannelChips, EntitySwitch,
│   │                    ViewTabs, StatusBadge, Pagination, FilePicker, MorePopover, StaleBadge
│   ├── organisms/       DataTable (toolbar, column picker, group-by, export, loading/empty/error),
│   │                    FilterBar, PeriodTiles, KpiRow, Heatmap, DataQualityBar, LineageDrawer,
│   │                    Dialog, CommandPalette, Sidebar, TopBar
│   └── templates/       AppShell, PageLayout (header + tabs + body), AuthLayout,
│                        EmptyState, ErrorState, LoadingState
├── pages/               one folder per nav group, one folder per screen
│   ├── profit/          Overview/, PnL/, Summary/, Mix/, Targets/, ...
│   ├── costs/           Products/, CogsBatches/, LandedCost/, CostImport/, Bundles/, Expenses/, ...
│   ├── b2b/  customers/  inventory/  exceptions/  channels/  reports/  settings/  auth/
├── services/            http/ (the only fetch), storage/ (the only localStorage),
│                        profit/, costs/, b2b/, ... (typed clients, one per API context)
├── hooks/               useApiGet, useRunner, useReportFilter, useMediaQuery
├── utils/               format/ (percent, number), xlsx/, cx/
├── config/              nav.ts (routes.ts and screenContracts.generated.ts stay at src/ root: generated
│                        artefacts whose path the spec packs name)
└── test/                setup.ts, render.tsx, guards/ (tokens, vendor, structure)
```

A screen folder, for example `pages/costs/CostImport/`:

```
CostImport.Layout.tsx     the screen (composes templates + organisms)
CostImport.Services.ts    the calls this screen makes, via services/costs
CostImport.Types.ts
CostImport.Tests.tsx
Parts/                    pieces only this screen uses
index.ts
```

### 3.2 Import direction

```
styles → atoms → molecules → organisms → templates → pages
                                   ↑                   ↑
                         hooks, utils, config      services (via X.Services.ts)
```

| Layer | May import | Must not import |
|---|---|---|
| atoms | styles, utils, types | any other component layer, services, hooks with data |
| molecules | atoms, UI hooks | organisms, templates, pages, services |
| organisms | atoms, molecules, organisms, hooks | templates, pages, `services/http` directly |
| templates | any component layer | pages, services |
| pages | everything below, own `Parts/` and `X.Services.ts` | another page |
| services | utils, config, types | components, pages, hooks |

### 3.3 Tailwind rules

- Tailwind v4 via `@tailwindcss/vite`. `design/tailwind.css` maps our tokens with
  `@theme inline`. The default palette, fonts, sizes, radii and shadows are reset
  (`--color-*: initial`, etc.), so only RCI tokens exist as utilities.
  - Utilities resolve to `var(--…)`, so dark, light and RAMA stay token swaps. No `dark:` variants.
  - `--spacing: 4px` keeps `p-2` = 8 px = `--space-2`.
- Arbitrary colour values (`bg-[#…]`, `text-[rgb(…)]`) are banned by the guard. Arbitrary
  sizes only with a `ponytail:`-style comment explaining why.
- Visual classes live in atoms and molecules. Pages and templates use layout utilities only:
  `flex`, `grid`, `gap-*`, `col-span-*`, `w-*`, `max-w-*`, `p-*`, `m-*`, responsive prefixes.
  The guard checks every `className` in `pages/` against that allow-list.
- Variants are a typed `Record<Variant, string>` inside the component, joined with `utils/cx`.
  No `tailwind-merge` or `class-variance-authority` unless a real conflict shows up.
- Migration safety: until the last phase Tailwind loads **without Preflight**. `app.css` moves
  into a lower cascade layer (`@layer legacy`), so unmigrated screens look unchanged and
  utilities win where both apply.

### 3.4 Enforcement and docs (machine-readable system)

- `test/guards/structure.test.ts`:
  - folder and suffix naming, barrels;
  - import direction, no page → page imports;
  - `fetch` only in `services/http`, `localStorage` only in `services/storage`;
  - no raw `<button|input|select|textarea|table>` in `pages/`;
  - page `className` allow-list;
  - no arbitrary colours.
  It starts with a per-folder allow-list of legacy files that only shrinks.
- `web/docs/`: `components.md` (registry: one row per component, layer, purpose, status),
  `conventions.md` (folders, naming, imports, Tailwind rules), `templates.md` (atom, molecule,
  organism, template, screen, service), `review-checklist.md`.
- `web/AGENTS.md` points every agent at those files.
- A dev-only `/dev/components` catalogue route shows every component in every state.
  It is excluded from the production build, like the annotation toolbar.

## 4. Migration (each phase one PR on its own branch; app works after every phase)

| Phase | Work | Visible change |
|---|---|---|
| 0 | This plan approved; decision recorded; `web/docs/*` rulebook; structure guard in report mode with today's allow-list | none |
| 1 | Tailwind wiring (no Preflight), token `@theme` mapping, `utils/cx`, `styles/` folder, `/dev/components` | none |
| 2 | Atoms + molecules rebuilt in their layer folders with Tailwind; `components/ui/*` re-exports from them so old imports keep working | none (same look) |
| 3 | Organisms + templates: DataTable, FilterBar, PageLayout, AppShell. `App.tsx` split into `app/App.tsx` + `app/Router.tsx` (lazy pages from `config/routes.ts`) | none; smaller bundles per screen |
| 4 | `services/http` + `services/storage` boundary; domain clients replace `api.ts` / `profitApi.ts` / `costsApi.ts` | none |
| 5 | Pages migrate one nav group per PR: profit, costs, b2b, customers + inventory + exceptions, channels + reports + settings + auth. Each moves to screen folders, uses components only, drops cross-page imports and deletes its `app.css` classes. Groups run in parallel (disjoint folders). | consistent spacing, controls and tables |
| 6 | Delete `app.css` and `components/ui`; enable Preflight; guard allow-list empty | final consistency pass |

Every phase:
- `npm test` (incl. axe, tokens, vendor and structure guards) and `npm run build`;
- a browser check of the touched screens at 1440 px and 390×844 against the mockup;
- STATUS.md and CHANGELOG.md updated.

No API, business logic or money rendering changes: `Money` / `When` keep their contracts.

## 5. Backend: long-term maintainability (`api/src/app`)

### 5.1 What the reference repo does on the backend

There is no backend boilerplate like the frontend one. Backend practice comes from three apps:
- `6.Insta-Story/3.Apps/1.Insta Story`: Fastify, Mongo, Redis, Kafka;
- `5.Stats/3.Jaldi-TheLate-Quick Commerce V2`: adds Typesense, AI providers and workers;
- `2.vertical-vs-horizontal-scaling/servers`: the same API in five frameworks.

The rules files (`rules/scoped/backend.md`, `api.md`) only lock run habits and one pagination
contract. The shared patterns:

| Pattern | In the repo | Value for RCI |
|---|---|---|
| Feature slices: `features/<x>/{router, controller, model, validation, types, keys, consumer}` | All three apps | We already slice by bounded context (spec §2), with stricter layers |
| `bootstrap/`: env validated fail-fast, logger, DB, Redis, queue, graceful shutdown | All | Have it: `settings.py` (pydantic), `platform/database.py`, `/healthz` + `/readyz`, worker SIGTERM handling |
| API never consumes queues; separate `workers.ts` with `WORKER_ROLES` | Quick Commerce V2 | Have the split (`scripts/run_sync_worker.py`). Adopt the roles switch when a second worker job exists. |
| Provider registry: one folder per provider + one line in a map, lazy import | `ai/ai.registry.ts` | Adopt for connectors: `ingestion/connectors/<provider>/` exists; add one registry map |
| Infra gate: DB/Redis failures → 503 + `Retry-After`; Redis calls time-boxed, degrade to null | `shared/mongo-gate.ts`, `shared/redisGateway.ts` | Adopt the Redis time-box when caching arrives. A 503 code needs an `errors.py` entry. |
| Idempotent consumers ("the store is the truth; counters move only by rows that changed") | `likes.consumer.ts` | Have it: content-hash idempotent raw store, revisions |
| HLD + one LLD per critical flow: call graph, sequence with retry branch, state machine, "edge cases found in code" | `docs/hld.html`, `docs/lld-add-product.html` | **Adopt**: we have one big HLD, no per-flow LLDs |
| README tables: env vars, scripts, run order | All | Partly (runbooks). Adopt one README per context. |
| "No CRUD service layer: controllers call models directly" | Insta Story README | **Reject**: money rules need a pure `domain/` and testable services |
| Dead code kept "for later episodes"; commented-out middleware | Insta Story | **Reject** (YAGNI; deletion over addition) |

Verdict: these are teaching apps tuned for throughput demos. On paper our context architecture
(domain / service / repo / api per context, cross-context via services) is stricter and fits a
finance app better. **Our problem is drift from what we declared, not the design.**

### 5.2 Audit of our API today

| Finding | Evidence |
|---|---|
| Routers hold SQL and business logic | 13 `api/` modules call `text(...)`: `costing/api/routes.py` 39×, `inventory` 29×, `reporting` 23×, `workspace/api/settings.py` 21×. 15 pydantic models live inside `costing/api/routes.py`. |
| Very large modules | `costing/api/routes.py` 1,762 lines / 28 endpoints; `b2b/api/routes.py` 30 endpoints; `profit/service/report.py` 803 lines |
| Repo layer mostly unused | Only 3 contexts have `repo/`; SQL lives in 31 service modules and 2 repo modules |
| Promised enforcement missing | AGENTS.md says `import-linter` contracts run in CI; no config exists anywhere |
| Shared HTTP plumbing in the wrong home | 24 modules import `app.workspace.api.deps` (session, CSRF, permission, demo guards). It is cross-cutting, so it belongs in `platform/` |
| Router-to-router coupling | `reporting` and `moneyback` import `profit.api`; `reporting` imports `workspace.api` |
| Uneven context shapes | `workspace` has no `domain/`; `ledger` has no `api/`; `platform` is flat modules |

Good and kept: pure `domain/` modules (0 SQL, 0 framework imports); golden-vector tests per
calc; error envelope; RLS + permission-scope dependencies; append-only raw store; separate worker.

### 5.3 Target conventions (per context)

```
app/<context>/
├── README.md        purpose, tables, endpoints, invariants, CALC/REQ ids
├── domain/          pure Decimal logic, no I/O, no framework (unchanged rule)
├── repo/            ALL SQL for this context: one module per aggregate (products.py, cost_batches.py)
├── service/         use cases: one module per use case or resource; transactions, audit, cross-context calls
└── api/
    ├── <resource>.py   thin router: parse → call service → map to wire. No SQL, no business rules.
    └── schemas.py      request/response models for the context
```

| Rule | Check |
|---|---|
| `text(` / SQL only in `repo/` (migration exceptions listed) | pytest architecture guard |
| `api/` imports only its own `service/`, `api/schemas`, `platform` | guard |
| Cross-context: only `<other>.service` (or a read-only projection view) | guard |
| `domain/` imports no `fastapi`, `sqlalchemy`, `app.platform` | guard (replaces the missing import-linter) |
| Module size: routers ≤ 400 lines, any module ≤ 600 (legacy allow-list shrinks) | guard |
| HTTP deps live in `app/platform/http/` (moved from `workspace/api/deps.py`, re-exported during migration) | guard |
| Connectors: `ingestion/connectors/<provider>/` + one registry map | review |
| Each critical flow has an LLD in `docs/lld/` (sync job, cost import, profit book build, B2B post) | review |

The guard is a pytest test (`api/tests/architecture/test_layers.py`) using `ast`. It needs no
new dependency and mirrors the frontend structure guard. It starts with an allow-list of
today's violations that only shrinks.

### 5.4 Backend migration (alongside the web phases; behaviour-preserving)

| Phase | Work |
|---|---|
| B0 | Architecture guard in report mode + allow-list; context README template; LLD template |
| B1 | Move `workspace/api/deps.py` → `platform/http/` (re-export shim); fix router-to-router imports |
| B2 | Split `costing/api/routes.py` per resource; SQL → `costing/repo/`; schemas → `api/schemas.py` |
| B3 | Same for inventory, reporting, workspace settings, moneyback, b2b, ingestion, alerts, customers (parallel per context) |
| B4 | LLDs for the four critical flows; context READMEs; guard allow-list empty |

Every phase:
- the full pytest suite and the golden vectors stay green;
- the OpenAPI document is unchanged, diffed before and after (`/api/v1/openapi.json`);
- no migration is needed, because no schema changes.

## 6. Open questions for the owner

1. Approve the two dev dependencies `tailwindcss` and `@tailwindcss/vite` (Tailwind v4, MIT).
2. Accept the reference repo's suffix naming (`X.Component.tsx`, `X.Layout.tsx`)?
   The alternative is plain `X.tsx` inside the folder.
3. Order. Recommended: web phase 0 + backend B0 first (guards and docs only, zero behaviour
   change), then web phases 1–4 and backend B1–B2 in parallel (disjoint folders), then page
   groups and the remaining contexts.
