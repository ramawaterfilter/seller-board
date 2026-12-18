# Missing data panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Missing data" dialog, opened from the data-quality bar, with tabs listing the products / orders behind each gap and in-place COGS and courier uploads.

**Architecture:** One read endpoint `GET /data-quality/items?kind=…` builds the profit book at order grain for the bar's scope and period and lists the flagged rows. The web dialog reuses `Dialog`, `Tabs`, `DataTable`, the CSV `download` helper and, through render props from `App.tsx`, the existing `CostImport` (compact) and `CourierActuals` components.

**Tech Stack:** FastAPI, SQLAlchemy (sync book), pytest on PostgreSQL 16; React 18 + TS, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-18-missing-data-panel-design.md`

## Global Constraints
- Read-only endpoint; same filters, auth (`current_user`) and store scope as `/data-quality`.
- Money on the wire as 4-dp string + currency; null never 0.
- No new route / SCR ID, no migration, no new dependency.
- Hidden and merged variants excluded from the COGS list (same rule as the bar).
- Uploads only through the existing `/cost-import` (validate -> commit) and `/courier/imports`.

## Review Focus
- Empty period / no stores in scope -> empty lists, 200 (not 500).
- More than 500 rows -> `total` is the full count, `items` capped at 500.
- Caller without profit scope -> empty lists (as `/data-quality`).
- Unknown `kind` -> 400 `VALIDATION_ERROR` envelope.
- Read-only user (demo / no `costing.write`) -> lists shown, no upload controls.

---

### Task 1: API list endpoint and courier check

**Files:**
- Create: `api/src/app/reporting/service/missing.py`
- Modify: `api/src/app/reporting/service/quality.py` (add `COURIER_PARTIAL` check), `api/src/app/reporting/api/quality.py` (route)
- Test: `api/tests/reporting/test_data_quality.py`

**Interfaces:**
- Produces `GET /api/v1/data-quality/items?kind=cogs|courier|payment_fees&<report filters>` ->
  `{kind, from, to, currency, total, items, stores: [{id, name}]}` where items are
  - cogs: `{variant_id, sku, title, store, currency, units, first_day, last_day}`
  - courier: `{order_id, order_ref, store, day, issue: "estimated" | "missing"}`
  - payment_fees: `{order_id, order_ref, store, day, fee: {amount, currency}}`
- Pure helpers `cogs_rows(cells, excluded, labels)`, `order_rows(cells, kind)` in `missing.py`.

- [ ] Tests: `test_missing_items_list_the_flagged_products_and_orders` (Sept IN: cogs items non-empty, every item's sku/title set, units > 0, count == bar's COGS_MISSING count; 2026-11-26: courier lists SYNTH-DQ-1 as `estimated`, payment_fees lists it with fee `-20.0000 INR`); `test_missing_items_scope_and_validation` (outsider -> total 0; `kind=bogus` -> 400); unit test `test_courier_partial_cells_are_missing` on `order_rows` with fake cells.
- [ ] Run, see them fail; implement; run the reporting tests green.

### Task 2: Web dialog

**Files:**
- Create: `web/src/components/organisms/MissingData/{MissingData.Component.tsx, MissingData.Types.ts, MissingData.Tests.tsx, index.ts}`
- Modify: `DataQualityBar` (button + props `renderCogsUpload`, `renderCourierUpload`), `Dialog` (`wide` prop), `CostImport` (`compact`, `onApplied`), `CourierActuals` (`onImported`), `App.tsx` wiring, organisms `index.ts`.

- [ ] Tests: tabs render rows from mocked `/data-quality/items`; "Download as cost CSV" builds `sku,receipt_date,unit_cost,currency,comment` rows; upload area absent without render prop.
- [ ] `npm test`, `npx tsc -b`, `npm run lint`, `npm run build` green.

### Task 3: Gates, browser check, commit
- [ ] Full pytest, ruff, check_register, reference_calcs, scan_cassettes; browser check on `/unified`; STATUS/CHANGELOG; commit `WP-34: missing data panel` and push.
