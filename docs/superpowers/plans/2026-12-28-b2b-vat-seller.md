# B2B for VAT_SELLER entities — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a GB legal entity posts B2B invoices and credit notes in GBP with VAT, the owner's dealer sheet imports as drafts, and the unified P&L and receivables show them in GBP, while the Indian GST path stays byte-for-byte the same.

**Architecture:** regime per legal entity (`tax.entity_setting.tax_regime`), VAT as its own tax bucket (`vat` columns, `supply_type = 'vat'`, `tax_split` in the domain), an effective-dated `tax.vat_rate` master, profit reading B2B facts in document currency, a sheet adapter in front of the existing import validator. Four PRs, one migration (PR 1).

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy text SQL / Alembic SQL migrations; React 18 + TS strict; pytest against the test DB (`set -a; . .tmp/test-db.env; set +a`), vitest.

**Spec:** `docs/superpowers/specs/2026-12-28-b2b-vat-seller-design.md`; change control `docs/governance/CC-002_b2b_vat_seller.md`.

## Global Constraints
- Decimal only; wire money 4-dp string + currency; HALF_EVEN per line at posting only.
- Regime values only `VAT_SELLER | GST_SELLER | CONSUMPTION_TAX | SALES_TAX_MF | MF_VAT`.
- No default tax rate: missing master row → 422 `VAT_RATE_MISSING` at approve/post, `rate_missing: true` on drafts.
- Migration additive, one per PR (`0040_b2b_vat_seller`), `upgrade head` / `downgrade -1` / `upgrade head`, one alembic head.
- Golden vectors GV-105..116, GV-144 and `engineering/*.json` untouched; `gst_split(taxable, rate, supply)` and `LineIn(qty, list, disc, rate, foc)` signatures unchanged.
- New error codes registered in `api/src/app/errors.py`: `VAT_RATE_MISSING`, `TAX_CODE_REQUIRED`, `TOTAL_MISMATCH`.
- Fixtures synthetic only: entity `SYNTH Water UK` (GB, GBP), customer `SYNTH Dealer Ltd`, invoice numbers `SYN/2026-27/01`.
- Module-size guard: domain ≤ 600 lines, api ≤ 400 (`api/tests/architecture`). Run it in every slice.
- Commit messages: `WP-31: … (REQ-xxx, CC-002)`; tests `@pytest.mark.req("REQ-107")` etc.
- Gates per slice: `pytest api/tests/b2b api/tests/golden api/tests/profit api/tests/architecture api/tests/platform/test_error_codes.py`, `ruff check api scripts`, `python engineering/check_register.py`, `python engineering/reference_calcs.py`, `uv run python api/tests/contract/scan_cassettes.py`; web slices add `npx vitest run src/pages/b2b`, `npx tsc -b`, `npm run lint`.

## Review Focus
1. A GST entity invoice posted after PR 1 must produce identical totals, columns and doc numbers as before (regression test replays `test_maker_checker_gst_and_internal_numbering`).
2. A VAT line whose rate is missing on the draft must not post, and must never be treated as 0 % at approve (test in Task 1.4).
3. Credit note on a VAT invoice: VAT negated in `v_posted_sales_fact`, `cgst = sgst = igst = 0`, bounds trigger still holds (Task 1.5).
4. Dealer sheet: invoice number carried down stops at the next non-blank number; a freight row before the first SKU row or with a price is an error, not silently dropped (Task 4.2).
5. Profit: a GBP document in a GBP reporting view must equal the posted taxable exactly (no INR round trip) (Task 2.2).

---

## PR 1 — `wp-31/vat-regime-core`: regime, VAT master, documents

### Task 1.1: Migration `0040_b2b_vat_seller`
**Files:** Create `api/alembic/versions/0040_b2b_vat_seller.py` + `.sql`; Test: `api/tests/b2b/test_b2b_vat.py`
**Interfaces:** Produces columns named in the spec: `tax.entity_setting.tax_regime`, `.vat_number`; table `tax.vat_rate`; `b2b.invoice.vat_total`, `.freight_vat`; `b2b.invoice_line.vat`, `.tax_code`, `.vat_rate_id`; `b2b.credit_note.vat_total`; `b2b.credit_note_line.vat`, `.tax_code`; view column `vat` appended to `b2b.v_posted_sales_fact`; `region_key` = `e.country` for `supply_type = 'vat'`.
- [ ] Write the SQL: new columns with defaults; `tax.vat_rate` mirroring `tax.hsn_rate` (0018:38-53) with `legal_entity_id` and `code`, exclusion `ex_vat_rate_overlap (legal_entity_id, code, daterange)`; drop the unnamed CHECKs at 0018:189, :190 (NOT NULL), :230 via `pg_constraint` lookup in a DO block and add named `ck_invoice_supply_type`, `ck_invoice_currency`, `ck_invoice_vat_bucket`, `ck_invoice_gst_bucket`, `ck_line_tax_key`; `hsn` nullable on both line tables; `CREATE OR REPLACE VIEW b2b.v_posted_sales_fact` with the extra column and the region CASE.
- [ ] Downgrade: `pass` when any row has `supply_type = 'vat'`, else drop the added columns/table and re-add the GST-only CHECKs (test both branches locally).
- [ ] Run: `export RCI_DATABASE_URL="$RCI_TEST_DATABASE_URL"; uv run alembic -c api/alembic.ini upgrade head && uv run alembic -c api/alembic.ini downgrade -1 && uv run alembic -c api/alembic.ini upgrade head && uv run alembic -c api/alembic.ini heads` → one head.
- [ ] Commit.

### Task 1.2: Domain `tax_split` and VAT totals
**Files:** Modify `api/src/app/tax/domain/gst.py`, `api/src/app/b2b/domain/documents.py`; Test: `api/tests/b2b/test_b2b_domain.py`
**Interfaces:** `VAT = "vat"`; `tax_split(taxable, rate, supply) -> tuple[Decimal, Decimal, Decimal, Decimal]`; `LineOut.vat`, `DocTotals.vat_total`, `DocTotals.freight_vat`, `DocTotals.freight_tax` becomes a 4-tuple; `gst_split` raises `ValueError` for `"vat"`.
- [ ] Failing tests: `test_tax_split_vat_single_bucket` (`tax_split(D("100"), D("0.2"), "vat") == (0,0,0,20)`), `test_gst_split_refuses_vat`, `test_invariant_vat_document_foots` (Hypothesis: grand == taxable + vat, cgst = sgst = igst = 0 for `supply="vat"`), extend `test_invariant_cgst_equals_sgst` to assert `vat == 0` for GST supplies.
- [ ] Run → fail. Implement. Run → pass. Golden: `pytest api/tests/golden -q` unchanged.
- [ ] Commit.

### Task 1.3: Tax master: regime, VAT rates, series for any entity
**Files:** Modify `api/src/app/tax/{repo/entity_settings.py,repo/hsn_rates.py→ add repo/vat_rates.py,service/masters.py,api/routes.py,api/schemas.py}`, `api/src/app/errors.py`; Test: `api/tests/b2b/test_b2b_vat.py`
**Interfaces:** `vat_rates.resolve(conn, workspace, entity_id, code, day) -> Rate | None`; `masters.entity_regime(conn, entity_id) -> str`; `POST /tax/vat-rates` body `{legal_entity_id, code, rate, effective_from, effective_to?, source_note}`; `POST /tax/vat-rates/{id}/approve` (checker ≠ maker, 403 `MAKER_CHECKER_VIOLATION`); `GET /tax/masters` adds `vat_rates[]` and `entities[].tax_regime`; `PUT /tax/entity-settings/{id}` accepts `tax_regime`, `vat_number`; `SeriesBody.doc_type` adds `export_invoice`.
- [ ] Failing API test `test_vat_rate_master_maker_checker_and_regime` (REQ-113): create, approve by the same user → 403, by another → 200; overlapping dates → 409; regime update; `flags()` ignores the VAT entity.
- [ ] Implement; register error codes; `pytest api/tests/platform/test_error_codes.py`.
- [ ] Commit.

### Task 1.4: Invoice context, lines and workflow by regime
**Files:** Modify `api/src/app/b2b/service/{invoices,common,workflow}.py`, `api/src/app/b2b/repo/invoices.py`, `api/src/app/b2b/api/schemas.py`; Test: `api/tests/b2b/test_b2b_vat.py`
**Interfaces:** `_context` returns `supply_type="vat"`, `currency=<store currency>`, `fx_rate=1`, `supplier_state_code=None` for `VAT_SELLER`; `LineBody.hsn: str | None`, `LineBody.tax_code: str | None` (`^[A-Z0-9_]{1,16}$`); `common.line_rates_for(conn, workspace, entity, regime, lines, day, required)`; `write_lines` writes `vat`, `tax_code`, `vat_rate_id`; `TOTALS_SET` adds `vat_total`, `freight_vat`.
- [ ] Failing test `test_vat_entity_invoice_draft_approve_post` (REQ-107, REQ-180): GB entity + GBP b2b store + external series; draft with `tax_code="STD"` before any rate → `rate_missing: true`; approve → 422 `VAT_RATE_MISSING`; add+approve rate 0.20; approve; post with `doc_no="SYN/2026-27/01"` → totals: taxable 100.00, vat 20.00, grand 120.00, `cgst=sgst=igst=0`, `currency="GBP"`; `export_mode` on a VAT entity → 400; `hsn` without `tax_code` on a VAT entity → 422 `TAX_CODE_REQUIRED`; GST entity with `tax_code` → 422.
- [ ] Regression: `pytest api/tests/b2b -q` all green (GST tests untouched).
- [ ] Commit.

### Task 1.5: Credit notes and the view
**Files:** Modify `api/src/app/b2b/service/credit_notes.py`, `api/src/app/b2b/repo/credit_notes.py`; Test: `api/tests/b2b/test_b2b_vat.py`
- [ ] Failing test `test_vat_credit_note_negates_vat_in_sales_fact` (REQ-108): partial credit note on the posted VAT invoice → `vat_total` negative in the view, `region_key = 'GB'`, bounds trigger refuses over-credit.
- [ ] Implement (`tax_split` with the invoice `supply_type`). Run. Commit.

### Task 1.6: Customers: currency and VAT number
**Files:** Modify `api/src/app/b2b/service/masters.py` (`CUSTOMER_FIELDS` += `currency`, `vat_number`), `api/src/app/b2b/repo/customers.py`, `api/src/app/b2b/api/schemas.py` (`CustomerBody.currency` pattern `^[A-Z]{3}$` default `INR`, `vat_number` ≤ 20), migration already has `b2b.customer.vat_number` (add in Task 1.1 SQL); Test `test_vat_customer_without_gstin` (REQ-106).
- [ ] Test, implement, run, commit. Update `api/src/app/b2b/README.md` tables/codes; CHANGELOG; STATUS.

## PR 2 — `wp-31/vat-profit-currency`: profit and receivables in document currency

### Task 2.1: Profit reads B2B facts per currency
**Files:** Modify `api/src/app/profit/repo/b2b.py`, `api/src/app/profit/service/book.py`, `api/src/app/b2b/repo/performance.py`, `api/src/app/b2b/service/performance.py`; Test: `api/tests/profit/test_b2b_currency.py`
**Interfaces:** `b2b_aggregates(...)` rows gain `currency`; `add_b2b` calls `convert(v, row.currency, day, c)`; tax = `cgst+sgst+igst+vat`; COGS batches matched by `currency = row.currency`.
- [ ] Failing test `test_vat_invoice_in_gbp_profit_without_inr_round_trip` (REQ-112): GBP view shows taxable 100.0000 and output tax 20.0000 exactly with no `ws.currency_rate` rows; INR view without a GBP→INR rate → `FX_MISSING` flag, null money.
- [ ] Implement; `pytest api/tests/profit api/tests/b2b -q`; commit.

### Task 2.2: Receivables in document currency
**Files:** Modify `api/src/app/b2b/service/receivables.py`, `api/src/app/b2b/repo/receivables.py`, `api/src/app/b2b/api/schemas.py` (`ReceiptBody.currency` no default; `fx_rate` = rate to the document currency); Test: `api/tests/b2b/test_b2b_vat.py::test_vat_receivable_receipt_in_gbp` (REQ-110).
- [ ] Rename `outstanding_inr` → `outstanding_base` + `base_currency` in the API payload (web updated in PR 3 same day; keep `outstanding_inr` as an alias one release). TDS expected only for GST entities.
- [ ] Test, implement, run, commit. CHANGELOG, STATUS.

## PR 3 — `wp-31/vat-web`: screens by regime

### Task 3.1: Tax masters page
**Files:** Modify `web/src/pages/b2b/TaxMasters/{TaxMasters.Layout.tsx,TaxMasters.Types.ts,TaxMasters.Tests.tsx}`
- [ ] Failing vitest `describe("REQ-113")`: entity list shows GB entity; regime select; VAT rate form posts `/tax/vat-rates`; approve button.
- [ ] Implement (drop the `['IN','India']` filter at :81; series for any entity). Run. Commit.

### Task 3.2: Invoice entry, invoices list/detail, customers, collections
**Files:** `web/src/pages/b2b/InvoiceEntry/*`, `Invoices/*`, `B2BCustomers/*`, `CollectionsList/*`, `Performance/*` (`inr()` helpers → `<Money value currency>` with the row currency)
- [ ] Failing tests: `describe("REQ-107")` VAT entity shows "Tax code" select, no "Place of supply", "Lines (prices before VAT)"; `describe("REQ-106")` currency select + VAT number; `describe("REQ-110")` collections show `base_currency`.
- [ ] Implement; `npx vitest run src/pages/b2b`, `tsc -b`, lint, axe test for `/b2b/*` routes (existing a11y suite). Commit. CHANGELOG, STATUS.

## PR 4 — `wp-31/dealer-sheet-import`: SCR-126 adapter

### Task 4.1: Import body defaults and per-entity customer lookup
**Files:** Modify `api/src/app/b2b/api/schemas.py` (`ImportBody.legal_entity_id: UUID | None`, `warehouse_code: str | None`, `tax_code: str | None`), `api/src/app/b2b/service/imports.py` (`COLUMNS` += optional `tax_code`; `hsn` optional when `tax_code` present; customers from `customer_repo.active_codes(conn, workspace, entity_id)`), `api/src/app/b2b/repo/customers.py`
- [ ] Failing test `test_import_template_vat_lines` (REQ-109): template with `tax_code=STD`, blank `hsn`, GB entity → drafts with `supply_type='vat'`.
- [ ] Implement, run, commit.

### Task 4.2: Dealer sheet adapter
**Files:** Create `api/src/app/b2b/domain/dealer_sheet.py` (pure: `MARKERS`, `to_template(rows, defaults) -> (headers, rows, notes)`; `FileError`), modify `service/imports.py::parse` to detect and convert; Test: `api/tests/b2b/test_dealer_sheet.py`
**Interfaces:** `to_template(headers: list[str], rows: list[list[str]], *, warehouse_code: str, tax_code: str, customers: dict[str, str]) -> tuple[list[str], list[list[str]], list[str]]` where `customers` maps lower-cased legal/trade name → customer_code.
- [ ] Failing tests: `test_sheet_carries_invoice_number_down`, `test_sheet_parses_both_date_formats` (`7/10/2026` → `2026-10-07`, `22-10-2026` → `2026-10-22`), `test_sheet_freight_rows_become_freight_charged`, `test_sheet_total_mismatch_is_an_error` (`TOTAL_MISMATCH`), `test_sheet_unknown_dealer_names_the_dealer`, `test_sheet_freight_before_first_line_is_an_error`, `test_sheet_currency_must_match_store`; all with `SYNTH Dealer Ltd`, `SYN/2026-27/01`.
- [ ] API test `test_dealer_sheet_imports_drafts_for_gb_entity` (REQ-109, REQ-182): validate_only → 0 errors, 2 documents; commit → drafts; second commit → `already_committed`.
- [ ] Implement; `pytest api/tests/b2b api/tests/architecture`; commit.

### Task 4.3: Import page and runbook
**Files:** `web/src/pages/b2b/B2BImport/*` (entity, warehouse, tax code selects; sheet note; history timezone from the store), `docs/runbooks/b2b-dealer-sheet.md` (owner steps: regime, VAT rates STD/ZERO, series `2026-27` external, B2B store GBP for the GB entity, customers, import, approve/post), CHANGELOG, STATUS.
- [ ] vitest `describe("REQ-109")` for the new controls; implement; gates; commit; PR text in `.tmp/PR_DESCRIPTION.md`.

## Owner steps after PR 4 is live (no agent data writes)
1. Tax masters: set Phoenix Water UK regime `VAT_SELLER`; add VAT codes `STD` 0.20 (and `ZERO` 0) from 2026-04-01; approve with a second user; add invoice series FY `2026-27`, prefix `PH/2026-27/`, external numbering.
2. Account settings: B2B store for Phoenix Water UK (channel b2b, GBP, Europe/London).
3. Customers: the two dealers (type dealer, country GB, currency GBP, unregistered, no GSTIN).
4. Import the sheet on SCR-126 with entity = Phoenix Water UK, warehouse `UK-WH`, tax code `STD`; approve and post each draft with its invoice number.
