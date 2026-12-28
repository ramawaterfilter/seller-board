# `b2b` context

## Purpose
Records manual B2B sales of the India entity: customers, territories, salespeople, invoices and
credit notes (draft -> approved -> posted, maker != checker), invoice import, receipts and
collections, and sales performance with commission. Documents are records only: no IRN /
e-invoice, no e-way bill and no GST filing is generated or sent anywhere.

Spec: `docs/05_Engineering_Specification.md` §7.4. Work package: WP-31 (slice 31a documents,
slice 31b collections and performance).

## Owned schema and tables
Schema `b2b`. Every business table carries `workspace_id`.

| Table | Purpose | Written by (module) | Mutability |
|---|---|---|---|
| `b2b.customer` | customer master (GSTIN / PAN masked unless `tax.identifier.read`) | `repo/customers.py` | revisioned |
| `b2b.territory`, `b2b.salesperson` | sales structure | `repo/masters.py` | mutable |
| `b2b.doc_series`, `b2b.doc_number_registry` | DC-10 numbering (`external` / `internal` gap-free) | `repo/masters.py`, `repo/documents.py` | series revisioned; registry append-only |
| `b2b.invoice`, `b2b.invoice_line` | invoices | `repo/invoices.py` | drafts editable; immutable once posted (DB triggers) |
| `b2b.dedup_check` | duplicate checks against channel orders | `repo/invoices.py` | append-only |
| `b2b.credit_note`, `b2b.credit_note_line` | credit notes against one posted invoice | `repo/credit_notes.py` | immutable once posted |
| `b2b.import_batch` | committed invoice files (sha256 idempotency) | `repo/imports.py` | append-only |
| `b2b.receipt`, `b2b.receipt_allocation` | receipts and their allocations | `repo/receivables.py` | append-only (a reversal is a new row) |
| `b2b.policy` | DSO window, ECL matrix, stock deduction per entity | `repo/receivables.py` | revisioned |
| `b2b.commission_rule` | commission rate per salesperson and basis | `repo/performance.py` | append-only |

Also read by SQL in `repo/`: `ws.store`, `ws.legal_entity`, `tax.entity_setting`,
`tax.gst_state`, `cost.product_variant`, `cost.cost_batch`, `inv.warehouse`,
`ledger.order_header`. `repo/demo.py` inserts the synthetic demo rows (incl. `ws.store`,
`tax.entity_setting`, `tax.hsn_rate`).

Migrations: `api/alembic/versions/0018_b2b_tax.py`, `0019_b2b_receivables_export.py`.

## Layout
| Layer | Modules | Notes |
|---|---|---|
| `domain/` | `documents.py`, `receivables.py` | pure Decimal logic, no I/O |
| `repo/` | `customers.py`, `masters.py`, `documents.py`, `invoices.py`, `credit_notes.py`, `stock.py`, `imports.py`, `receivables.py`, `performance.py`, `demo.py` | all SQL for this context |
| `service/` | `masters.py`, `invoices.py`, `workflow.py`, `credit_notes.py`, `stock.py`, `imports.py`, `receivables.py`, `performance.py`, `demo.py`, `common.py` | validation, savepoints, DB guard -> envelope codes; sync functions run through `run_sync` |
| `api/` | `masters.py`, `invoices.py`, `credit_notes.py`, `imports.py`, `receivables.py`, `performance.py`, `routes.py` (aggregator), `schemas.py`, `common.py` | thin routers |

`app.main` includes `api/routes.py`, which aggregates the resource routers in their published
order. Route handler names are the OpenAPI operationIds: do not rename them. `api/schemas.py`
pins `__module__` on `ImportBody` and `RuleBody` so their module-qualified OpenAPI schema names
stay stable. Transactions and the audit row come from `app.platform.http.records`
(`run_read` / `run_write`).

## Endpoints
All under `/api/v1/b2b`. `b2b.read` reads, `b2b.write` makes drafts / customers / imports,
`b2b.approve` approves and posts (`api/common.py`).

| Method | Path | Permission | Service call | Error codes |
|---|---|---|---|---|
| GET | `/lookups` | read | `masters.lookups` | |
| GET, POST, PATCH | `/customers[/{customer_id}]` | read / write | `masters.list_customers`, `create_customer`, `update_customer` | `GSTIN_INVALID`, `GSTIN_REQUIRED`, `COUNTERPARTY_REQUIRED`, `CUSTOMER_EXISTS`, `REVISION_CONFLICT` |
| POST | `/territories`, `/salespeople` | write | `masters.create_territory`, `create_salesperson` | `TERRITORY_EXISTS`, `SALESPERSON_EXISTS` |
| GET, POST, PUT, DELETE | `/invoices[/{invoice_id}]` | read / write | `invoices.*` | `CUSTOMER_INACTIVE`, `B2B_STORE_MISSING`, `SUPPLIER_STATE_MISSING`, `B2B_DUPLICATE_REF`, `B2B_DOC_IMMUTABLE` |
| POST | `/invoices/{invoice_id}/approve`, `/post`, `/dedup-override`, `/cancel`, `/compliance-refs` | approve | `workflow.*` | `MAKER_CHECKER_VIOLATION`, `HSN_RATE_MISSING`, `LUT_MISSING`, `TAX_RATE_CHANGED`, `B2B_DUPLICATE_OF_CHANNEL_ORDER`, `DOC_NO_*`, `DOC_SERIES_MISSING`, `CANCEL_REQUIRES_FULL_CREDIT_NOTE`, `COMPLIANCE_REF_SET_ONCE` |
| POST | `/invoices/{invoice_id}/acknowledge`, `/reopen` | write | `workflow.acknowledge`, `workflow.reopen` | `INVALID_STATE_TRANSITION` |
| POST | `/credit-notes[/{note_id}/approve, /post]` | write / approve | `credit_notes.*` | `CN_EXCEEDS_INVOICE`, `MAKER_CHECKER_VIOLATION` |
| GET, POST | `/import` | read / write | `imports.history`, `imports.run` | `IMPORT_TOO_LARGE`, `IMPORT_COLUMNS`, `IMPORT_HAS_ERRORS` |
| GET | `/receivables` | read | `receivables.aging`, `list_receipts` | |
| POST | `/receipts`, `/receipts/{receipt_id}/reverse` | write / approve | `receivables.record_receipt`, `reverse_receipt` | `ALLOCATION_*`, `CURRENCY_MISMATCH`, `ALREADY_REVERSED` |
| GET, PUT | `/policy[/{entity_id}]` | read / approve | `receivables.policy`, `ecl_matrix_json`, `put_policy` | `VALIDATION_ERROR`, `REVISION_CONFLICT` |
| GET | `/performance` | read | `performance.period`, `performance`, `list_rules` | `VALIDATION_ERROR` |
| POST | `/commission-rules` | approve | `performance.add_rule` | |

## Invariants
- Posted invoices and credit notes are immutable (DB triggers, REQ-180); corrections only by
  credit note; a posted invoice is cancelled only through a posted full-value credit note.
  Trigger messages map to envelope codes in `service/common.py::guarded`.
- Maker != checker for approve and post (`service/workflow.py`, `service/credit_notes.py`, and
  the DB trigger `MAKER_CHECKER_VIOLATION`).
- GST split from the approved, effective-dated `tax.hsn_rate` via `app.tax.service.masters`;
  no rate at approval -> 422 `HSN_RATE_MISSING`, never a default rate; CGST = SGST intra-state.
- A sale is never counted twice: exact reference to a Shopify draft order or Amazon Business
  order blocks (CALC-100); a near match needs the maker's acknowledgement.
- Import `validate_only` writes nothing (not even audit); `commit` writes drafts only, once per
  file sha256.
- Money is `Decimal`; the wire is 4-dp strings (`platform.http.records.wire`). Receipts are
  append-only; TDS withheld is a recoverable asset; realised FX difference is on the allocation.

## Register IDs implemented
| ID | Kind | Where | Test |
|---|---|---|---|
| CALC-093, CALC-094 | calculation | `domain/documents.py`, `app.tax.domain.gst` | GV-105..GV-107; `api/tests/b2b/test_b2b_domain.py` |
| CALC-095 | calculation | `service/credit_notes.py`, `service/performance.py` | GV-108 |
| CALC-096, CALC-097 | calculation | `domain/receivables.py`, `service/performance.py`, `service/stock.py` | GV-109, GV-110 |
| CALC-098, CALC-099 | calculation | `domain/receivables.py`, `service/receivables.py` | GV-111, GV-112 |
| CALC-100 | calculation | `service/invoices.py::check_duplicates`, `service/imports.py` | GV-113 |
| CALC-103 | calculation | `service/performance.py` | GV-116 |
| REQ-106..REQ-111, REQ-113..REQ-115, REQ-180, REQ-182 | requirement | `api/`, `service/` | `api/tests/b2b/test_b2b_api.py` |

Golden vectors run in `api/tests/golden/test_vectors.py`.

## Cross-context calls
| Direction | Other context | Through | Why |
|---|---|---|---|
| out | `tax` | `app.tax.service.masters` (`rates`, `valid_lut`), `app.tax.domain.gst` | HSN rates, LUT, GST split and supply type |
| out | `inventory` | `app.inventory.service.movements.record` | stock deduction at posting (F-M09) |
| out | `profit` | `app.profit.service.report.today_in` | performance default period (India time) |
| out | `workspace` | `app.workspace.service.rbac.permitted` | unmasked GSTIN / PAN |
| in | `tax` | `app.b2b.service.masters` (`lookups`, `create_series`) | tax masters screen and document series |
| in | `profit` | `app.b2b.service.invoices.list_invoices`, `credit_notes.list_notes` | document numbers in the channel mix |

## Background jobs
None. `service/demo.py` seeds synthetic masters and documents for demo / test workspaces.

## Tests
- Unit and API: `api/tests/b2b/`, `api/tests/profit/test_mix.py`
- Golden vectors: `api/tests/golden/` (CALC-093..CALC-100, CALC-102, CALC-103)
- Invariants: `test_invariant_cgst_equals_sgst`, `test_invariant_allocation_conservation`,
  `test_invariant_vat_document_foots` (CC-002)
- VAT_SELLER entities (CC-002, migration 0040): `api/tests/b2b/test_b2b_vat.py`. The entity's
  `tax.entity_setting.tax_regime` picks the path in `service/invoices._context`: a VAT entity
  invoices in its B2B store's currency, lines carry `tax_code` (rate from `tax.vat_rate`, maker !=
  checker, 422 `VAT_RATE_MISSING` at approval, 422 `TAX_CODE_REQUIRED` on a line without one),
  `supply_type = 'vat'`, no supplier state / place of supply / export mode; credit notes reverse
  VAT through `tax_split`; `b2b.v_posted_sales_fact.vat` and `region_key = entity country`.
- Layer rules: `api/tests/architecture/test_layers.py`
