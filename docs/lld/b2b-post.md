# LLD: `b2b-post` (B2B invoice / credit note, draft -> approved -> posted)

Written from the code at the commit below; every box names a module and function that was
opened. Spec: `docs/05_Engineering_Specification.md` §7.4 (B2B document state machine), §3.7.
Rules: root `AGENTS.md` rule 17, `.claude/rules/errors.md`. Context README: `api/src/app/b2b/README.md`.

| | |
|---|---|
| Trigger | HTTP, all under `/api/v1/b2b`: `POST /invoices`, `PUT /invoices/{id}`, `DELETE /invoices/{id}`, `POST /invoices/{id}/{approve,acknowledge,dedup-override,reopen,post,cancel,compliance-refs}`, `POST /credit-notes`, `POST /credit-notes/{id}/{approve,post}`. No arq task, scheduler or connector calls approve or post. |
| Contexts | `b2b` (owner), `tax` (HSN rates, LUT, GST split), `inventory` (stock movements), `platform` (transaction, audit), read by `profit` |
| Register IDs | WP-31; F-M02, F-M03, F-M09; REQ-107, REQ-108, REQ-180, REQ-182 (also REQ-110, REQ-114, REQ-115 downstream); CALC-023, CALC-093, CALC-094, CALC-095, CALC-096, CALC-100; GV-105, GV-106, GV-107, GV-108, GV-109, GV-113; SCR-123, SCR-124, SCR-125 |
| Last verified against code | `9eb3efa`, 2026-12-16 |

**Not in this flow (does not exist):** no IRN / e-invoice generation, no e-way bill, no GST
filing, no call to any GST, IRP or e-way bill portal. `workflow.py::compliance_refs` only
*records* references obtained elsewhere, once. Documents are internal records (R0-R3 make no
external writes).

## 1. Module call graph
Every request runs inside `app/platform/http/records.py::run_write` (one DB transaction opened by
`app/platform/database.py::Database.transaction`, which sets `app.workspace_id` for RLS; the
service runs via `session.run_sync`; `app/platform/audit.py::append_audit` writes the audit row
with `trace_id` in the same transaction; Decimals leave as 4-dp strings through `records.py::wire`).
Permissions: `api/common.py` `WRITE` = `b2b.write`, `APPROVE` = `b2b.approve`
(`app/platform/http/deps.py::require_permission`, which also blocks demo workspaces with
403 `DEMO_READ_ONLY`).

```
api/invoices.py::create_invoice / update_invoice            (WRITE, maker)
  -> service/invoices.py::create_draft / update_draft
       -> service/common.py::load                          (update: row lock + revision check)
            -> repo/documents.py::lock                     (SELECT ... FOR UPDATE)
       -> service/invoices.py::_customer                   -> repo/customers.py::get
       -> service/invoices.py::_context                    -> repo/invoices.py::b2b_store, supplier_state
            -> app.tax.domain.gst::supply_type             (intra_state | inter_state | export_* | sez_*)
       -> service/invoices.py::_lines                      -> repo/invoices.py::known_variants_and_warehouses
       -> service/invoices.py::_totals(required=False)
            -> service/common.py::line_rates               (missing rate allowed on a draft -> None)
                 -> app.tax.service.masters::rates         -> app.tax.repo.hsn_rates::all_rates
                 -> app.tax.domain.gst::resolve_rate       (approved rows, longest HSN prefix, effective-dated)
            -> domain/documents.py::compute(posting=False) (CALC-093 taxable, CALC-023 allocate, CALC-094 gst_split; exact)
       -> repo/invoices.py::insert, set_totals, write_lines | update_draft (+ write_lines)
api/invoices.py::delete_invoice -> service/invoices.py::delete_draft -> repo/invoices.py::soft_delete

api/invoices.py::acknowledge (WRITE)  -> service/workflow.py::acknowledge
api/invoices.py::override   (APPROVE) -> service/workflow.py::override -> repo/invoices.py::override_dedup
       both -> service/invoices.py::check_duplicates      (CALC-100)
                 -> repo/invoices.py::dedup_candidates    (ledger.order_header: Shopify draft orders, Amazon Business orders)
                 -> domain/documents.py::normalise_ref, window_match
                 -> repo/invoices.py::record_dedup        (b2b.dedup_check)

api/invoices.py::approve (APPROVE, checker)
  -> service/workflow.py::approve
       -> service/common.py::load                          (FOR UPDATE, REVISION_CONFLICT)
       -> service/workflow.py::_not_maker                  (403 MAKER_CHECKER_VIOLATION)
       -> repo/invoices.py::stored_lines
       -> service/invoices.py::_totals(required=True)      (422 HSN_RATE_MISSING; compute(posting=True) quantises HALF_EVEN)
       -> app.tax.service.masters::valid_lut               (sez_lut / export_lut only; 422 LUT_MISSING)
       -> repo/invoices.py::realisation_months + domain/receivables.py::add_months  (export_invoice only)
       -> service/invoices.py::check_duplicates            (blocked -> workflow.py::_block 422; warning unacknowledged -> 422)
       -> service/common.py::guarded                       (savepoint; trigger text -> envelope code)
            -> repo/invoices.py::write_lines, approve      (status approved, checker_id, customer_snapshot, quantised totals)
api/invoices.py::reopen (WRITE) -> service/workflow.py::reopen -> repo/invoices.py::reopen (trigger clears checker_id)

api/invoices.py::post (APPROVE)
  -> service/workflow.py::post
       -> service/common.py::load, workflow.py::_not_maker
       -> service/invoices.py::_totals(required=True)      (re-verify: same hsn_rate_id per line, same grand_total, CGST = SGST)
       -> service/invoices.py::check_duplicates
       -> service/common.py::attach_number                 (DC-10 numbering)
            -> repo/documents.py::lock_series              (b2b.doc_series FOR UPDATE)
            -> domain/documents.py::DOC_NO, internal_doc_no
            -> repo/documents.py::register                 (b2b.doc_number_registry INSERT ... ON CONFLICT DO NOTHING)
            -> repo/documents.py::advance_series           (internal mode only)
       -> service/common.py::guarded -> repo/invoices.py::post
       -> service/stock.py::dispatch                       (F-M09 / CALC-096)
            -> repo/stock.py::deduction_enabled, invoice_lines
            -> app.inventory.service.movements::record     (kind 'removed', whole units only)

api/invoices.py::cancel (APPROVE) -> service/workflow.py::cancel -> guarded -> repo/invoices.py::cancel
api/invoices.py::compliance_refs (APPROVE) -> service/workflow.py::compliance_refs -> guarded -> repo/invoices.py::set_compliance_refs

api/credit_notes.py::create_note (WRITE)
  -> service/credit_notes.py::create
       -> service/common.py::load(invoice)                 (must be posted)
       -> repo/credit_notes.py::invoice_lines              (with credited_qty / credited_taxable of approved + posted notes)
       -> app.tax.domain.gst::gst_split, quantise, cn_deadline
       -> repo/credit_notes.py::insert, insert_line
api/credit_notes.py::approve_note (APPROVE) -> service/credit_notes.py::approve -> guarded -> repo/credit_notes.py::approve
api/credit_notes.py::post_note (APPROVE)
  -> service/credit_notes.py::post
       -> service/common.py::attach_number(doc_type 'credit_note')
       -> guarded -> repo/credit_notes.py::post
       -> service/stock.py::restock                        -> repo/stock.py::sellable_return_lines
                                                           -> app.inventory.service.movements::record (kind 'adjust')

Downstream readers (no write path into b2b):
  app/profit/repo/b2b.py::b2b_aggregates, b2b_doc_counts, first_day   -> b2b.v_posted_sales_fact only
  app/profit/repo/mix.py, app/profit/repo/lineage.py                  -> b2b.v_posted_sales_fact only
  app/profit/repo/read.py::B2B_DUPLICATE (in EXCLUDED)                -> b2b.v_channel_order_exclusion
  app/b2b/service/receivables.py::aging, record_receipt -> app/b2b/repo/receivables.py::open_invoices (status 'posted')
```

## 2. Sequence (happy path, retry and failure)
```mermaid
sequenceDiagram
    participant M as Maker (b2b.write)
    participant K as Checker (b2b.approve)
    participant A as api/invoices.py
    participant W as platform/http/records.py::run_write
    participant S as service/workflow.py
    participant C as service/common.py
    participant R as repo/invoices.py + repo/documents.py
    participant DB as Postgres (b2b, tax, inv)

    M->>A: POST /b2b/invoices (InvoiceBody)
    A->>W: run_write(create_draft, "b2b.invoice_drafted")
    Note over W,DB: BEGIN; set_config('app.workspace_id')
    W->>R: service/invoices.py::create_draft -> insert, set_totals, write_lines (savepoint)
    alt ux_b2b_invoice_extref violated
        A-->>M: 409 B2B_DUPLICATE_REF
    else customer on hold / no B2B store / no supplier state
        A-->>M: 422 CUSTOMER_INACTIVE / B2B_STORE_MISSING / SUPPLIER_STATE_MISSING
    end
    W->>DB: append_audit; COMMIT
    A-->>M: 201 {id, revision: 1}

    K->>A: POST /invoices/{id}/approve {revision}
    A->>W: run_write(workflow.approve)
    Note over W,DB: BEGIN (one transaction: lock, checks, update, audit)
    S->>C: load -> repo/documents.py::lock (SELECT ... FOR UPDATE)
    alt revision differs
        A-->>K: 409 REVISION_CONFLICT
    else checker is the maker
        A-->>K: 403 MAKER_CHECKER_VIOLATION
    else status is not draft
        A-->>K: 409 INVALID_STATE_TRANSITION
    else no approved tax.hsn_rate valid on doc_date
        A-->>K: 422 HSN_RATE_MISSING
    else LUT supply without a valid LUT
        A-->>K: 422 LUT_MISSING
    else exact reference to a channel order and not overridden
        A-->>K: 422 B2B_DUPLICATE_OF_CHANNEL_ORDER (dedup_check rows roll back too)
    else amount/date near match not acknowledged
        A-->>K: 422 DEDUP_WARNING_UNACKNOWLEDGED
    else ok
        S->>R: guarded: write_lines (quantised), approve (status approved, checker_id)
        R->>DB: tg_invoice_line_guard, tg_invoice_guard pass
        W->>DB: append_audit "b2b.invoice_approved"; COMMIT
        A-->>K: 200 {id, revision, grand_total}
    end

    K->>A: POST /invoices/{id}/post {revision, doc_no?}
    A->>W: run_write(workflow.post)
    Note over W,DB: BEGIN: invoice row lock, then series row lock
    S->>C: load + _not_maker (403) + status approved (409)
    S->>S: _totals(required=True); compare hsn_rate_id per line and grand_total
    alt rate or totals changed since approval
        A-->>K: 409 TAX_RATE_CHANGED (reopen, re-approve)
    else reference now matches a channel order
        A-->>K: 422 B2B_DUPLICATE_OF_CHANNEL_ORDER
    end
    S->>C: attach_number
    C->>DB: SELECT b2b.doc_series ... FOR UPDATE
    alt no series for (entity, fy, doc_type)
        A-->>K: 422 DOC_SERIES_MISSING
    else external mode, doc_no empty / malformed
        A-->>K: 422 DOC_NO_REQUIRED / DOC_NO_INVALID
    else external mode, number already in registry for the FY
        A-->>K: 409 DOC_NO_DUPLICATE
    else internal mode, doc_no supplied
        A-->>K: 422 DOC_NO_NOT_ALLOWED
    else ok
        C->>DB: INSERT doc_number_registry ON CONFLICT DO NOTHING (internal: loop next_no, then advance_series)
        S->>R: guarded: repo/invoices.py::post (status posted, doc_no, numbering_mode)
        S->>DB: stock.py::dispatch -> inv movements (if b2b.policy.stock_deduction)
        W->>DB: append_audit "b2b.invoice_posted"; COMMIT
        A-->>K: 200 {id, revision, doc_no, stock: {moved, skipped}}
    end
    Note over A,DB: Any AppError or DB error rolls back the whole transaction:<br/>no registry row, no series advance, no stock movement, no audit row -> numbering stays gap-free.<br/>No automatic retry: the client reloads and resends with the current revision.
```

## 3. State machine
Same machine for `b2b.invoice` and `b2b.credit_note` (column `status`, CHECK
`draft | approved | posted | cancelled`). Enforced twice: the service raises clear codes first,
then `b2b.tg_doc_guard()` (latest body in `0019_b2b_receivables_export.sql`, triggers
`tg_invoice_guard` / `tg_cn_guard` from `0018_b2b_tax.sql`) rejects any other transition.

```
(new) --create_draft / credit_notes.create (maker)--> draft
draft --update_draft / acknowledge / override (revision+1)--> draft
draft --delete_draft (soft: deleted_at)--> draft [hidden; deleted_at only allowed while draft]
draft --approve [checker != maker, rates, LUT, dedup]--> approved
approved --reopen [trigger clears checker_id, approved_at]--> draft
approved --post [checker != maker, totals unchanged, number attached]--> posted
draft | approved --cancel [invoice: no credit note needed]--> cancelled
posted --cancel [invoice only; posted full-value invoice_cancellation note]--> cancelled
posted --compliance_refs [set once]--> posted
```

| From | Event | Guard | To | Side effects (tables, audit) |
|---|---|---|---|---|
| (new) | `invoices.create_draft` | customer active; B2B store and supplier state exist; 1..200 lines with known variant / warehouse; discount <= line value | `draft` | `b2b.invoice`, `b2b.invoice_line`; audit `b2b.invoice_drafted` |
| `draft` | `invoices.update_draft` | revision matches; status draft (else 409 `B2B_DOC_IMMUTABLE`) | `draft` | lines replaced (DELETE allowed only on draft lines), `dedup_status` reset to `unchecked`; audit `b2b.invoice_draft_updated` |
| `draft` | `invoices.delete_draft` | status draft | `draft` + `deleted_at` | soft delete; audit `b2b.invoice_draft_deleted` |
| `draft` | `workflow.acknowledge` (maker) | duplicate check not `blocked` | `draft` | `dedup_status` = acknowledged / clear; `b2b.dedup_check` |
| `draft` | `workflow.override` (checker) | not maker; check is `blocked` | `draft` | `dedup_status` = overridden, `dedup_override_reason/by`; audit with reason |
| `draft` | `workflow.approve` | not maker; approved HSN rate per line; LUT for `*_lut`; dedup clear / acknowledged / overridden | `approved` | quantised lines and totals, `checker_id`, `customer_snapshot`, `lut_id`, `realisation_due_date`; audit `b2b.invoice_approved` |
| `approved` | `workflow.reopen` | status approved | `draft` | trigger sets `checker_id`, `approved_at` NULL; audit `b2b.invoice_reopened` |
| `approved` | `workflow.post` | not maker; same `hsn_rate_id` and `grand_total`; CGST = SGST; dedup; number attached | `posted` | `doc_no`, `numbering_mode`, `posted_at/by`; `b2b.doc_number_registry` (+ `b2b.doc_series.next_no`); `inv` movement if policy on; audit `b2b.invoice_posted` |
| `draft`, `approved` | `workflow.cancel` | none in service; trigger allows | `cancelled` | `cancelled_at/by`, `cancel_reason`; no number consumed |
| `posted` | `workflow.cancel` | `credit_note_id` given (else 422); trigger: that note is posted, `reason = invoice_cancellation`, same invoice, `grand_total` equal | `cancelled` | `cancel_credit_note_id`; audit `b2b.invoice_cancelled` |
| `posted` | `workflow.compliance_refs` | status posted; each ref settable once (trigger `COMPLIANCE_REF_SET_ONCE`) | `posted` | `irn`, `ewb_no`, shipping bill, `port_code` columns; audit `b2b.invoice_refs_recorded` |
| (new) credit note | `credit_notes.create` | invoice posted; note date >= invoice date; per line Σ(qty, taxable) <= invoice line | `draft` | `b2b.credit_note`, `b2b.credit_note_line` (`gst_deadline` from `cn_deadline`) |
| `draft` note | `credit_notes.approve` | not maker; draft | `approved` | trigger `tg_cn_bounds` re-checks `CN_EXCEEDS_INVOICE` |
| `approved` note | `credit_notes.post` | not maker; approved; number attached | `posted` | `doc_no`; `restock` of SELLABLE lines if policy on |

Terminal states: `posted` (credit note), `cancelled` (invoice and credit note).
States that can never be left: `cancelled` (no transition out in `tg_doc_guard`); a posted
credit note (the trigger's `posted -> cancelled` branch requires `TG_TABLE_NAME = 'invoice'`).
A posted invoice can only move to `cancelled`. There is no service path that cancels a credit
note (the trigger would allow draft / approved -> cancelled, but no route calls it).

Immutability after post (REQ-180): `tg_doc_guard` compares `to_jsonb(NEW)` and `to_jsonb(OLD)`
minus an allow-list (`status`, cancel columns, the set-once compliance references,
`updated_at`, `revision`) and raises `B2B_DOC_IMMUTABLE`; `tg_line_guard` blocks
INSERT / UPDATE / DELETE of lines whose parent is not `draft`; DELETE of a non-draft header
raises `B2B_DOC_IMMUTABLE`, and `app_rw` has no DELETE grant on `b2b.invoice` /
`b2b.credit_note` at all (only on the line tables, for draft line replacement). Table CHECKs also
hold `checker_id <> maker_id`, `posted => doc_no`, `cgst_total = sgst_total`.

## 4. Data touched
| Table | Read / write | Key / idempotency | Lock or isolation |
|---|---|---|---|
| `b2b.invoice` | R/W | PK `id`; `revision` compare in `common.py::load`; `ux_b2b_invoice_docno (legal_entity_id, fy, doc_no)`; `ux_b2b_invoice_extref (legal_entity_id, external_ref_type, external_ref)` for live non-cancelled rows | `SELECT ... FOR UPDATE` (`repo/documents.py::lock`); RLS `workspace_isolation`; triggers `tg_invoice_fy`, `tg_invoice_guard` |
| `b2b.invoice_line` | R/W (draft only) | `UNIQUE (invoice_id, line_no)`; replaced wholesale by `write_lines` | `tg_invoice_line_guard` takes `FOR SHARE` on the parent |
| `b2b.credit_note`, `b2b.credit_note_line` | R/W | `ux_b2b_cn_docno`; `linked_invoice_id`, `linked_invoice_line_id` | `FOR UPDATE` via `load`; `tg_cn_guard`, `tg_cn_line_guard`, `tg_cn_bounds` |
| `b2b.doc_series` | R/W | `UNIQUE (legal_entity_id, fy, doc_type)`; `numbering_mode` external (default) / internal; `next_no` | `FOR UPDATE` (`repo/documents.py::lock_series`) serialises posting per series |
| `b2b.doc_number_registry` | W (insert only) | PK `(legal_entity_id, fy, doc_no)` shared by invoices and credit notes; `ON CONFLICT DO NOTHING RETURNING` = claim | append-only (SELECT, INSERT grant only) |
| `b2b.dedup_check` | W (insert only) | none (one row per match per check) | append-only |
| `b2b.customer` | R | `id`; snapshot copied into `invoice.customer_snapshot` at approval | none |
| `b2b.policy` | R | `legal_entity_id`; `stock_deduction` flag | none |
| `tax.hsn_rate` | R | approved rows, `effective_from..effective_to`, longest HSN prefix (`gst.py::resolve_rate`); `invoice_line.hsn_rate_id` pins the row used | none |
| `tax.entity_setting` | R | `state_code` (supplier state), `export_realisation_months` | none |
| `tax.lut` | R | `UNIQUE (legal_entity_id, fy)`; `masters.valid_lut` | none |
| `ws.store` | R | the entity's active `channel = 'b2b'` store | none |
| `cost.product_variant`, `inv.warehouse` | R | line validation | none |
| `ledger.order_header` | R | Shopify `draft_orders` and Amazon `is_business_order` candidates (CALC-100) | none |
| `inv.stock_movement` (via `app.inventory.service.movements.record`) | W | reference `B2B {doc_no}` / `B2B return {doc_no}` | same transaction as the post |
| `platform.audit_log` | W | `trace_id`, action, entity id | same transaction (`run_write`) |
| `b2b.v_posted_sales_fact` (view) | R by profit | invoice lines (+) for `posted`/`cancelled`, credit-note lines (-) for `posted`, header freight rows | `security_invoker` (RLS of the caller) |
| `b2b.v_channel_order_exclusion` (view) | R by profit | posted invoices with `dedup_status = 'overridden'` and an `external_ref` | `security_invoker` |
| `b2b.receipt_allocation` (later) | — | `tg_allocation_bounds`: only to `posted` invoices, outstanding = grand_total - posted credit notes - allocations | `FOR SHARE` on the invoice |

**How profit sees B2B.** Only through `b2b.v_posted_sales_fact` (`app/profit/repo/b2b.py`,
`mix.py`, `lineage.py`); drafts and approved documents never reach the P&L. A cancelled invoice
stays in the view (+) and its posted cancellation credit note appears (-), so it nets to zero
(CALC-095, GV-108). **Channel-order duplicate exclusion:** when a checker overrode a blocked
match and the invoice is posted, `b2b.v_channel_order_exclusion` lists its `external_ref`;
`app/profit/repo/read.py::B2B_DUPLICATE` (part of `EXCLUDED`) removes the matching Shopify draft
order / Amazon Business order from channel sales, so a sale is counted once (CALC-100, GV-113).
**Receivables:** only `posted` invoices are open (`repo/receivables.py::open_invoices`);
posted credit notes reduce the outstanding; allocations to non-posted invoices fail with
`ALLOCATION_INVOICE_NOT_POSTED` (SCR-125).

## 5. Edge cases found in code
| Case | Where handled (module:function) | Behaviour |
|---|---|---|
| Stale revision / concurrent edit | `service/common.py::load` | row lock `FOR UPDATE`, then 409 `REVISION_CONFLICT`; revision comes in the body, not `If-Match` |
| Maker approves, posts or overrides own document | `service/workflow.py::_not_maker`, `service/credit_notes.py::approve/post`; DB `tg_doc_guard` and CHECK `checker_id <> maker_id` | 403 `MAKER_CHECKER_VIOLATION` |
| Draft line without an approved rate | `service/common.py::line_rates(required=False)` | draft saved with rate 0, `detail()` returns `rate_missing = true` |
| No approved, effective rate at approval / post | `service/common.py::line_rates(required=True)` | 422 `HSN_RATE_MISSING`, never a default rate |
| A longer-prefix or new rate approved between approve and post | `service/workflow.py::post` (`hsn_rate_id` compare) | 409 `TAX_RATE_CHANGED`; reopen and re-approve |
| Intra- vs inter-state | `app.tax.domain.gst::supply_type`, `gst_split` | same state -> CGST = SGST = taxable x rate / 2; else IGST; `*_lut` -> zero (GV-106, GV-107) |
| Rounding of the legal document | `domain/documents.py::compute(posting=True)`, `gst.py::quantise` | each line quantised HALF_EVEN to 0.01 at approval; totals are sums of quantised lines |
| Invoice discount larger than line value | `domain/documents.py::taxable` -> `service/invoices.py::_totals` | 422 `DISCOUNT_EXCEEDS_VALUE` |
| Freight GST rate | `domain/documents.py::principal_rate` | rate of the highest-taxable line (ties -> higher rate), marked CA to confirm |
| SEZ / export under LUT without a valid LUT | `service/workflow.py::approve` | 422 `LUT_MISSING` |
| Exact reference equals a channel order | `service/invoices.py::check_duplicates`, `workflow.py::_block` | 422 `B2B_DUPLICATE_OF_CHANNEL_ORDER`; the whole request rolls back (including its `dedup_check` rows) |
| Amount within 1.00 and date within 3 days | `domain/documents.py::window_match`, `workflow.py::approve` | 422 `DEDUP_WARNING_UNACKNOWLEDGED` until the maker calls `acknowledge` |
| Same reference on two live invoices | unique index `ux_b2b_invoice_extref`, `service/common.py::unique_violation` | 409 `B2B_DUPLICATE_REF` |
| External number missing / malformed / reused | `service/common.py::attach_number` | 422 `DOC_NO_REQUIRED` / 422 `DOC_NO_INVALID` (regex `^[A-Za-z0-9/-]{1,16}$`; the body allows 40 chars) / 409 `DOC_NO_DUPLICATE` |
| Number supplied to an internal series | `service/common.py::attach_number` | 422 `DOC_NO_NOT_ALLOWED` |
| Internal number already taken by an imported document | `service/common.py::attach_number` loop | skips to the next free number, then `advance_series`; gap-free otherwise because a failed post rolls back registry and series |
| Internal number longer than 16 chars | `domain/documents.py::internal_doc_no` | `ValueError` (series CHECK `char_length(prefix) + pad_width <= 16` prevents it at creation) |
| No series for the FY | `service/common.py::attach_number` | 422 `DOC_SERIES_MISSING` |
| Edit or delete after approval | `service/invoices.py::update_draft/delete_draft`; `tg_line_guard` | 409 `B2B_DOC_IMMUTABLE` |
| Cancel a posted invoice without a credit note | `service/workflow.py::cancel`; `tg_doc_guard` | 422 `CANCEL_REQUIRES_FULL_CREDIT_NOTE` (also when the note is not posted, not `invoice_cancellation`, or not full value) |
| Credit note over the invoice line | `service/credit_notes.py::create`; `tg_cn_bounds` at approve / post | 422 `CN_EXCEEDS_INVOICE` |
| Credit note on a non-posted invoice / dated before it | `service/credit_notes.py::create` | 409 `INVALID_STATE_TRANSITION` / 422 `VALIDATION_ERROR` |
| Full cancellation note | `service/credit_notes.py::create` (`reason == invoice_cancellation`) | every invoice line at its full qty and taxable plus header freight; GST always reversed; fails with `CN_EXCEEDS_INVOICE` if any partial note was already approved or posted |
| Commercial (non-GST) note | `service/credit_notes.py::create` (`gst_adjusted = false`) | CGST / SGST / IGST zero (table CHECK) |
| Fractional quantity with stock deduction on | `service/stock.py::dispatch/restock` | only whole units move; the rest is returned as `skipped` |
| Stock deduction off | `repo/stock.py::deduction_enabled` | `{moved: 0, skipped: 0}`, no movement |
| Cancelling a posted invoice | `service/workflow.py::cancel` | no stock reversal; stock returns only through SELLABLE lines of a posted credit note (`restock`) |
| Compliance reference re-set | `tg_doc_guard` set-once loop | 409 `COMPLIANCE_REF_SET_ONCE`; `workflow.py::compliance_refs` keeps existing values for omitted keys |
| Demo workspace | `app/platform/http/deps.py::require_permission` | 403 `DEMO_READ_ONLY` on every write |

## 6. Errors
All raised as `app.errors.AppError` and rendered in the envelope
`{"error":{"code","message","details":{},"trace_id"}}`; DB trigger messages are mapped by
`service/common.py::guarded` (`GUARD_CODES`).

| Code | Status | When |
|---|---|---|
| `REVISION_CONFLICT` | 409 | body `revision` differs from the locked row |
| `MAKER_CHECKER_VIOLATION` | 403 | maker approves, posts or overrides; DB trigger backstop |
| `DEMO_READ_ONLY` | 403 | any write in a demo workspace |
| `NOT_FOUND` | 404 | document or customer missing, soft-deleted or in another workspace (RLS) |
| `INVALID_STATE_TRANSITION` | 409 | wrong source status for approve / post / reopen / acknowledge / override / refs; trigger |
| `B2B_DOC_IMMUTABLE` | 409 | edit / delete of a non-draft document or its lines |
| `B2B_DUPLICATE_REF` | 409 | external reference already on another live invoice |
| `TAX_RATE_CHANGED` | 409 | rate row or totals differ between approval and post |
| `DOC_NO_DUPLICATE` | 409 | external number already in `b2b.doc_number_registry` for the entity and FY |
| `COMPLIANCE_REF_SET_ONCE` | 409 | a recorded IRN / e-way bill / shipping-bill reference changed |
| `HSN_RATE_MISSING` | 422 | no approved rate for a line's HSN on `doc_date` (approve, post) |
| `LUT_MISSING` | 422 | `sez_lut` / `export_lut` without a LUT valid on `doc_date` |
| `B2B_DUPLICATE_OF_CHANNEL_ORDER` | 422 | exact reference matches a Shopify draft order or Amazon Business order, not overridden |
| `DEDUP_WARNING_UNACKNOWLEDGED` | 422 | near match (amount, date window) not acknowledged |
| `DOC_SERIES_MISSING` | 422 | no `b2b.doc_series` for entity, FY and doc type |
| `DOC_NO_REQUIRED` | 422 | external series, no `doc_no` |
| `DOC_NO_INVALID` | 422 | external `doc_no` fails `^[A-Za-z0-9/-]{1,16}$` |
| `DOC_NO_NOT_ALLOWED` | 422 | internal series, `doc_no` supplied |
| `CANCEL_REQUIRES_FULL_CREDIT_NOTE` | 422 | posted invoice cancelled without a posted full-value cancellation note |
| `CN_EXCEEDS_INVOICE` | 422 | credit notes exceed an invoice line (qty or taxable) |
| `CUSTOMER_INACTIVE`, `B2B_STORE_MISSING`, `SUPPLIER_STATE_MISSING`, `PLACE_OF_SUPPLY_REQUIRED`, `FX_RATE_REQUIRED`, `LINES_REQUIRED`, `DISCOUNT_EXCEEDS_VALUE`, `VALIDATION_ERROR` | 422 | draft validation (`service/invoices.py::_customer`, `_context`, `_lines`, `_totals`) |

## 7. Tests that cover it
| Test | Covers |
|---|---|
| `api/tests/b2b/test_b2b_api.py::test_maker_checker_gst_and_internal_numbering` (REQ-107, REQ-180) | GV-105 / GV-106 totals via API; `REVISION_CONFLICT`; maker approve and post -> 403; `DOC_NO_NOT_ALLOWED`; internal gap-free numbering (a draft consumes no number); SQL-level UPDATE / DELETE of posted rows and lines refused; `app_rw` DELETE permission denied; PUT after post -> 409 |
| `api/tests/b2b/test_b2b_api.py::test_inter_state_missing_rate_and_rate_change` (REQ-107) | IGST inter-state (GV-107); draft `rate_missing`; approve -> 422 `HSN_RATE_MISSING`; rate maker-checker; post after a new approved rate -> 409 `TAX_RATE_CHANGED` |
| `api/tests/b2b/test_b2b_api.py::test_credit_notes_bounds_external_numbers_and_cancellation` (REQ-108) | credit note GST reversal; `CN_EXCEEDS_INVOICE`; external series `DOC_NO_REQUIRED`; `CANCEL_REQUIRES_FULL_CREDIT_NOTE`; full cancellation note then cancel; `v_posted_sales_fact` nets a cancelled invoice to zero |
| `api/tests/b2b/test_b2b_api.py::test_duplicates_of_channel_orders` (REQ-182) | `B2B_DUPLICATE_OF_CHANNEL_ORDER`; `B2B_DUPLICATE_REF`; checker override then approve; `DEDUP_WARNING_UNACKNOWLEDGED` then maker `acknowledge` |
| `api/tests/b2b/test_b2b_api.py::test_compliance_flags_and_set_once_refs` (REQ-113) | refs recorded on a posted invoice; `COMPLIANCE_REF_SET_ONCE` |
| `api/tests/b2b/test_b2b_api.py::test_masters_drafts_lut_and_settings_paths` (REQ-106, REQ-113) | draft edit / delete (404 after delete); approve -> reopen clears checker; cancel of a non-posted invoice; `CUSTOMER_INACTIVE`; `B2B_STORE_MISSING`; `LUT_MISSING`; series prefix + pad > 16 -> `DOC_NO_INVALID` at series creation |
| `api/tests/b2b/test_b2b_api.py::test_stock_deduction_on_dispatch_and_sellable_return` (REQ-114) | `dispatch` writes `removed`, sellable credit note `restock` writes `adjust` (CALC-096) |
| `api/tests/b2b/test_b2b_api.py::test_receivables_tds_aging_msme_and_reversal` (REQ-110) | posted invoices open in receivables; `ALLOCATION_EXCEEDS_OUTSTANDING` |
| `api/tests/b2b/test_b2b_api.py::test_b2b_in_profit_commission_and_elimination` (REQ-115, REQ-182) | `v_posted_sales_fact` in the P&L (CALC-095); override + post removes the Shopify draft order from channel orders via `v_channel_order_exclusion` |
| `api/tests/b2b/test_b2b_api.py::test_demo_seed_posts_documents_through_the_workflow` (REQ-107) | demo seed goes through approve / post, not direct inserts |
| `api/tests/b2b/test_b2b_domain.py::test_invariant_cgst_equals_sgst` (REQ-107) | CGST = SGST, IGST exclusive, totals foot, quantised at posting |
| `api/tests/b2b/test_b2b_domain.py::test_invariant_allocation_conservation` | CALC-023 invoice-discount allocation sums back exactly |
| `api/tests/b2b/test_b2b_domain.py::test_taxable_rules_and_freight_principal_rate` | CALC-093 taxable, discount > value raises, freight principal rate and tie rule, free-of-cost line out of Sales (GV-109) |
| `api/tests/b2b/test_b2b_domain.py::test_gst_masters_rules` | `india_fy`, GSTIN check with a `SYNTH` value, `resolve_rate` (missing -> None), `cn_deadline` |
| `api/tests/b2b/test_b2b_domain.py::test_flags_unknown_aato_and_numbers` | `normalise_ref`, `dedup_status`, `internal_doc_no` and its 16-char limit |
| `api/tests/golden/test_vectors.py::test_golden_vector` | GV-105, GV-106, GV-107, GV-108, GV-109, GV-113 have adapters in `ADAPTERS` (domain functions) |
| `web/src/pages/b2b/InvoiceEntry/InvoiceEntry.Tests.tsx` — `REQ-107 invoice entry (SCR-123)`: "saves a draft with decimal-string lines and the discount as a fraction", "shows the read-only note instead of the form without the maker role" | draft creation from the UI, maker role gate |
| `web/src/pages/b2b/Invoices/Invoices.Tests.tsx` — `REQ-107 / REQ-108 / REQ-180 invoices (SCR-124)`: "never offers approval to the maker; a checker approves and posts with the revision", "drafts a credit note from a posted invoice", "shows posted documents read-only to a viewer: no write or approval actions" | maker != checker in the UI, revision sent, credit note entry, read-only posted |
| `web/src/pages/b2b/CollectionsList/CollectionsList.Tests.tsx` — `REQ-110 / REQ-111 collections (SCR-125)` | receipts against posted invoices |

Gaps (no test yet):
- `DOC_NO_DUPLICATE` (409) and `DOC_SERIES_MISSING` (422) at posting; `DOC_NO_INVALID` at posting
  (only covered at series creation).
- Internal-number skip loop when an imported document already holds the next number.
- Fractional quantities with stock deduction (`skipped` count) and cancelling a posted invoice
  (no automatic stock reversal; untested and undocumented as intended behaviour).
- Credit-note maker approve / post -> 403 (only invoice maker-checker is tested via API).
- `PLACE_OF_SUPPLY_REQUIRED`, `FX_RATE_REQUIRED`, `LINES_REQUIRED`, `DISCOUNT_EXCEEDS_VALUE`,
  `SUPPLIER_STATE_MISSING` have no API test.
- No concurrency test for two posts on the same series (relies on the `doc_series` row lock).
- Code observation, not a test gap only: `workflow.py::cancel` has no status check and
  `tg_doc_guard` allows `cancelled -> cancelled` with the cancel columns in the allow-list, so a
  second `/cancel` on a cancelled invoice can overwrite `cancel_reason`, `cancelled_at` and
  `cancel_credit_note_id`.
- Divergence from spec §7.4: the spec allows the maker to post after approval and names
  `If-Match`; the code refuses the maker at post (403) and checks the body `revision`.
- `app/errors.py` holds no code enum; the B2B codes above are not registered there or in an
  OpenAPI enum as `.claude/rules/errors.md` asks.
- No IRN / e-invoice, e-way bill or GST filing exists, so none is tested.
