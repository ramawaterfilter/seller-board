# B2B for VAT_SELLER entities (UK dealer invoices) — design

Owner decision 2026-12-28 (chat: "Build UK VAT B2B path"). Change control: [CC-002](../../governance/CC-002_b2b_vat_seller.md).
Status: design; nothing built yet. Tax treatment ⚠ UNVERIFIED until the owner / UK accountant confirms.

## Intent
The owner sells to UK dealers from the GB legal entity (Phoenix Water UK, GBP) and keeps those
invoices in a sheet (dealer, invoice number, date, SKU, unit price, quantity, freight). They want
these sales in RCI: B2B documents, receivables and the B2B channel of the unified P&L, next to
the Indian GST B2B that WP-31 already built.

## What blocks it today (map at HEAD `5f1da17`)
- The B2B module is Indian-GST only: domestic documents are forced to `INR`
  (`api/src/app/b2b/service/invoices.py:61`, CHECK `doc_type = 'export_invoice' OR currency = 'INR'`
  in `api/alembic/versions/0018_b2b_tax.sql:230`), need a GST supplier state (`:42-46`,
  `supplier_state_code NOT NULL` 0018:190) and a place of supply, `supply_type` is limited to six
  GST values (0018:189), every line needs an `hsn` (0018:248) and an approved GST rate
  (`service/common.py:64`), tax is split CGST/SGST/IGST (`tax/domain/gst.py:71`).
- Profit reads B2B facts as INR (`profit/repo/b2b.py:8`, `profit/service/book.py:143`) and B2B COGS
  only from INR cost batches (`profit/repo/b2b.py:33`).
- Tax masters UI lists only Indian entities (`web/src/pages/b2b/TaxMasters/TaxMasters.Layout.tsx:81`);
  compliance flags run over every posted invoice (`tax/service/masters.py:156`).
- Register: F-M01..M10 describe GST B2B; no feature covers a VAT-regime B2B document. CALC-113 already
  defines the canonical regime enum `VAT_SELLER | GST_SELLER | CONSUMPTION_TAX | SALES_TAX_MF | MF_VAT`
  and CALC-052 the output tax line for VAT/GST.

## Goals / non-goals / anti-goals
- Goals: a legal entity carries a tax regime; a `VAT_SELLER` entity posts B2B invoices and credit
  notes in its store currency with one VAT rate per line from an effective-dated master; the
  dealer sheet imports as drafts; posted documents flow to receivables and to the unified P&L in
  GBP; the Indian GST path is unchanged (golden vectors GV-105..116, GV-144 untouched).
- Non-goals: no UK VAT return / MTD filing, no HMRC API, no EC sales list, no reverse-charge or
  OSS logic, no commodity codes, no multi-currency invoices for a VAT entity (document currency =
  store currency), no change to Indian compliance flags.
- Anti-goals: VAT booked into the IGST column; a default tax rate when the master has none
  (rule 17: 422, never a default); hard-coded `GBP` or `0.20` anywhere; a sale counted under two
  channels; real dealer names or invoice numbers in repo fixtures.

## Approaches
1. **Regime per legal entity, VAT as its own tax bucket (chosen).** `tax.entity_setting.tax_regime`
   decides the path; VAT amounts get their own columns (`vat`, `vat_total`, `freight_vat`) and a
   new `supply_type = 'vat'`; CGST/SGST/IGST stay 0 on VAT documents. Honest storage, small
   domain change (one extra tuple element), readers add one column.
2. Book VAT into `igst` with a regime flag. Smallest diff, but a UK legal document would show its
   VAT as IGST in the tables, detail screens and exports. Rejected (misreports tax).
3. Treat UK dealer sales as `export_invoice` documents of the Indian entity with an FX rate.
   Wrong seller entity, wrong tax (LUT/IGST), INR base. Rejected.

## Design

### Tax master (context `tax`)
- `tax.entity_setting.tax_regime TEXT NOT NULL DEFAULT 'GST_SELLER'`, CHECK in the canonical
  enum; `vat_number TEXT NULL` (free text, ≤ 20). The GB entities are set to `VAT_SELLER` by the
  owner in Tax masters (no data migration guesses from `country`).
- New table `tax.vat_rate` mirroring `tax.hsn_rate`: `id, workspace_id, legal_entity_id, code
  (^[A-Z0-9_]{1,16}$, e.g. STD, RED, ZERO), description, rate NUMERIC(9,6) 0..1,
  effective_from, effective_to, source_note, maker_id, checker_id, approved_at, created_at,
  revision`; exclusion constraint on (legal_entity_id, code, daterange); maker ≠ checker approval
  like HSN rates. Resolution: approved row for (entity, code) valid on `doc_date`, else 422
  `VAT_RATE_MISSING`.
- API: `POST /tax/vat-rates`, `POST /tax/vat-rates/{id}/approve`, `GET /tax/masters` returns
  `vat_rates` and each entity's `tax_regime`; `PUT /tax/entity-settings/{id}` accepts
  `tax_regime`, `vat_number`. `SeriesBody.doc_type` also accepts `export_invoice` (existing gap).
- Compliance flags (`tax/service/masters.py::flags`) skip entities whose regime is not
  `GST_SELLER`.

### Documents (context `b2b`)
- Migration `0040_b2b_vat_seller` (additive; the three CHECKs below are widened by dropping the
  unnamed constraint and adding a named wider one, no data is lost; downgrade restores the GST-only
  CHECKs only when no VAT rows exist, else `pass` like 0018/0019):
  - `b2b.invoice`: `vat_total NUMERIC(18,4) NOT NULL DEFAULT 0`, `freight_vat NUMERIC(18,4) NOT NULL
    DEFAULT 0`; `supplier_state_code` nullable; CHECK currency: `doc_type = 'export_invoice' OR
    currency = 'INR' OR supply_type = 'vat'`; CHECK supply_type adds `'vat'`; CHECK
    `supply_type = 'vat' OR (vat_total = 0 AND freight_vat = 0)`; CHECK `supply_type <> 'vat' OR
    (cgst_total = 0 AND sgst_total = 0 AND igst_total = 0 AND supplier_state_code IS NULL AND
    place_of_supply IS NULL)`.
  - `b2b.invoice_line`: `vat NUMERIC(18,4) NOT NULL DEFAULT 0`, `tax_code TEXT NULL`,
    `vat_rate_id UUID NULL REFERENCES tax.vat_rate`; `hsn` nullable; CHECK `hsn IS NOT NULL OR
    tax_code IS NOT NULL`.
  - `b2b.credit_note`: `vat_total`; `b2b.credit_note_line`: `vat`, `tax_code`; `hsn` nullable.
  - `b2b.v_posted_sales_fact`: append column `vat` (all four branches; credit-note branches
    negated). `region_key` for VAT documents = the entity's country code (`'GB'`), not `'EXPORT'`:
    `CASE WHEN i.supply_type = 'vat' THEN e.country ELSE tax.gst_region_key(i.place_of_supply) END`
    with a join to `ws.legal_entity`.
- Domain `b2b/domain/documents.py`: `LineOut` and `DocTotals` gain `vat` / `vat_total` /
  `freight_vat`; `compute(..., supply)` calls `tax_split(taxable, rate, supply)` =
  `(*gst_split(...), ZERO)` for GST supplies and `(0, 0, 0, taxable * rate)` for `'vat'`;
  `grand_total` adds `vat`. `gst_split` keeps its signature and its ValueError-free behaviour
  (golden adapters call it positionally). `principal_rate` unchanged (freight follows the
  principal line, UK rule is the same: ancillary supply follows the main supply ⚠ accountant).
- `tax/domain/gst.py`: `VAT = "vat"`; `tax_split`; `gst_split` raises `ValueError` for `'vat'`
  (never silently halves it).
- Service `_context`: when the entity's regime is `VAT_SELLER`: `currency` = the B2B store's
  currency (`ws.store.currency`), `fx_rate = 1`, `doc_type = 'invoice'`, `supply_type = 'vat'`,
  `supplier_state_code = None`, `place_of_supply = None`, `lut_mode = False`; `export_mode` is
  refused (`400 VALIDATION_ERROR`). Lines: `tax_code` required (`422 TAX_CODE_REQUIRED`), `hsn`
  ignored; rates via `vat_rate.resolve(entity, code, day)`; drafts tolerate a missing rate
  (`rate_missing`), approve/post require it (`VAT_RATE_MISSING`). GST entities: `hsn` required as
  today, `tax_code` refused.
- Workflow post: equality checks compare `vat_total` too; the `cgst_total == sgst_total` check
  stays (both 0). Numbering unchanged: UK series are `numbering_mode external` rows per FY in
  Tax masters; `DOC_NO` already accepts `PH/2026-27/06`. FY label stays `tax.india_fy` (April to
  March) — the owner's UK series uses the same split ("2026-27"); documented as an assumption.
- Credit notes: copy the invoice's `supply_type`; `tax_split` with the stored line rate.
- Customers: `currency` becomes settable (`CustomerBody.currency`, default `INR`); for a
  `VAT_SELLER` entity the master requires `country = 'GB'`-style ISO code, allows
  `gst_registration_type = 'unregistered'` without GSTIN (already allowed) and adds optional
  `vat_number`. Customer codes stay unique per entity; the import looks codes up per entity
  (fixes the workspace-wide `active_codes` collision).

### Profit and receivables
- `profit/repo/b2b.py`: group by `f.currency`; `book.py::add_b2b` converts from that currency
  (`convert(v, currency, day, c)`), tax = `cgst + sgst + igst + vat`. B2B COGS: cost batches in
  the document's currency, not `'INR'`.
- `performance.py`, receivables: amounts stay in document currency; `outstanding_inr` becomes
  `outstanding_base` in the entity's store currency (label from the API, no `INR` literal);
  receipts: `fx_rate` is the rate to the **document** currency (1 when equal). TDS panels hidden
  for VAT entities (TDS 194Q is Indian). Quarter certificates untouched (GST entities only).

### Dealer sheet import (SCR-126)
- `service/imports.py` detects the owner's sheet by header (`Dealer Name, Invioce Number, Date,
  Month, SKU, Category, Selling Price, Quantity, Total, Currency, Month`) and maps it to the
  template before validation: `invoice_key` = invoice number carried down to the blank rows
  under it; `customer_code` = the active customer of the chosen entity whose `legal_name` or
  `trade_name` equals `Dealer Name` (case-insensitive) else `UNKNOWN_CUSTOMER` naming the dealer;
  `doc_date` from `d/m/yyyy` or `dd-mm-yyyy`; rows whose SKU is `Shipping Charges` / `Freight
  Charges` (no price) become `freight_charged` of their invoice; `list_price` = `Selling Price`,
  `disc_pct = 0`, `qty`; `Total` is checked against `qty × price` (error `TOTAL_MISMATCH` beyond
  0.01); `currency` must equal the entity store currency; `external_ref_type = legacy_invoice`,
  `external_ref` = invoice number (dedup by CALC-100 and prefilled as `doc_no` at posting).
- `ImportBody` gains `legal_entity_id` (required for the sheet format), `warehouse_code` and
  `tax_code` defaults (the sheet has neither). The template path is unchanged except that
  `hsn` may be blank when `tax_code` is given.
- Commit creates drafts only (as today); approve and post stay maker ≠ checker in the UI.
- PII: dealer names are business counterparties and live only in `b2b.customer` on the server;
  fixtures use `SYNTH Dealer Ltd`. Customer city / postcode are not in the sheet.

### Web
- Tax masters: entities of every country; regime select + VAT number on the entity form; VAT
  rate form (entity, code, rate, effective from, note) and approve; series for any entity.
- Invoice entry: when the customer's entity is `VAT_SELLER`: lines show "Tax code" (select from
  approved VAT codes) instead of HSN, no place of supply / supply type, amounts in the document
  currency, label "Lines (prices before VAT)". Invoices list and detail: tax columns show
  "VAT" for VAT documents and CGST/SGST/IGST for GST ones; money formatted in `row.currency`
  (the `inr()` helpers go). Customers: currency select, VAT number, GSTIN rules only for GST
  entities. Import page: entity, warehouse and tax code defaults, sheet format note.

## Rules kept
Decimal only; 4-dp wire strings with currency; HALF_EVEN at posting per line; null + flag, never
0 (`rate_missing`); additive migration, one per PR, downgrade tested; posted documents immutable
(`tg_doc_guard` compares the whole row, so the new columns are covered); maker ≠ checker; error
codes registered in `api/src/app/errors.py` (`VAT_RATE_MISSING`, `TAX_CODE_REQUIRED`,
`TOTAL_MISMATCH`, `REGIME_MISMATCH` reused for export_mode on a VAT entity); canonical regime enum;
no vendor names; register IDs in tests (REQ-106 customers, REQ-107 invoice entry, REQ-108 credit
notes, REQ-109 import, REQ-110 receivables, REQ-112 unified P&L, REQ-113 tax masters) plus CC-002 in
commit messages.

## Open points for the owner / accountant (UNVERIFIED)
1. Dealer prices in the sheet are **before VAT** and the standard rate applies (assumed STD 20 %):
   grand total = 1.2 × sheet total. If dealers are invoiced without VAT, import with a `ZERO` code.
2. UK financial-year label April–March ("2026-27") for the series.
3. Freight VAT follows the principal line's rate.
4. Receivables base currency for GB = GBP (no INR translation of UK debts).

## What is left to the builder
Exact SQL of the widened CHECKs, test fixture values, the VAT rate seed (none shipped: the owner
enters STD / ZERO), label copy, and the order of the four slices in the plan.
