# Marketplace uploads (SCR-138, WP-23, F-J06, REQ-186)

Manual Amazon / Walmart files for stores that have no connector. Route `/channels/uploads`;
API `/api/v1/marketplace-uploads` (contract in `api/src/app/ingestion/README.md`). No data is
sent to Amazon or Walmart. The store must have a legal entity and channel `amazon` or `walmart`.

## Preparing the four files
Download the blank or example template per report type (`GET …/templates/{report_type}`);
map the native marketplace report into it first - native downloads are not accepted, except the
Amazon All Orders report (orders) and the Amazon transaction report (all types), below. UTF-8 CSV
or TSV, header row exactly as the template (no extra, missing or duplicate columns), at most
3 MB and 5,000 data rows, no cell starting with `=`, `+` or `@`. Amounts: digits with up to
4 decimals, no symbols or thousands separators; `currency` must be the store currency
(`IMPORT_CURRENCY` otherwise; no FX is inferred). Dates `YYYY-MM-DD` in the store timezone.

| Report | Key | Rules |
|---|---|---|
| orders | `order_id` + `line_id` | one row per order line; `gross_ex_tax`, `discount_ex_tax`, `tax` exclude / add tax separately; all lines of an order share one date; `quantity` 1..1,000,000; `cogs`, `shipping`, `ads`, `overhead` are line totals, blank = unknown (0 only when confirmed); `fees_complete` yes/no; order `settlement_amount` >= 0 |
| refunds | `refund_id` | import the orders first; positive `refund_ex_tax` / `tax_reversal`, at least one non-zero; `returned_quantity` = units back; optional `return_condition` SELLABLE (default when units > 0) / UNSELLABLE / PENDING, only SELLABLE allows a `cogs_reversal` (0 = no return, then `cogs_reversal` must be 0 or blank); cumulative refunds never exceed the line's net sale or sold quantity; refund `settlement_amount` <= 0 |
| fees | `fee_id` | import the orders first; `fee_amount` positive = charge, negative = reversal, never 0; optional `category` Marketplace (default) or Advertising; net Advertising per day never below zero |
| settlements | `settlement_id` | one row per deposit; `deposit` signed |

`settlement_id` and `settlement_amount` are filled together or left blank together; they only
feed deposit reconciliation (section 4), never profit.

### Amazon "All Orders" report (owner request 2026-12-24)
The native Amazon Seller Central *All Orders* report (`amazon-order-id`, `purchase-date`,
`item-status`, `item-price`, `item-tax`, ...) is accepted for the **orders** report type of an
Amazon store without re-mapping; it is converted to the template above on the server:

- only lines with `item-status` Shipped import; pending / unshipped and cancelled lines are
  counted in a warning and import from a later report once shipped;
- `order_id` = `amazon-order-id`, `line_id` = `sku`, `date` = `purchase-date` in the store
  timezone, `product` = `product-name` (200 chars), `currency` = the report's `currency`;
- `gross_ex_tax` = item + shipping + gift-wrap price less their tax columns (shipping charged to
  the buyer counts in sales); `tax` = those tax columns; `discount_ex_tax` = item + ship promotion
  discounts taken ex tax pro rata (the report states promotions tax-inclusive);
- costs blank, `fees_complete` = no, no settlement link; fees and refunds still come from their
  own files;
- an `Account` column (the owner's export marks the seller account; one account = one store)
  must be narrowed with the page's *Account value* field when the file holds several values
  (`IMPORT_FORMAT` otherwise). Buyer and shipping-address columns are never read or stored; only
  the file's SHA-256 is kept with the batch.

### Amazon "Date Range" transaction report (owner request 2026-12-26)
The monthly transaction download (Payments → Reports repository → Transaction; preamble lines,
then `date/time`, `settlement id`, `type`, `order id`, `sku`, `product sales`, `selling fees`,
`fba fees`, `total`, ...) is accepted for **every** report type of an Amazon store. Upload the
same file once per type; each pass picks its lines (`ingestion/domain/amazon_transaction.py`):

| Type | Lines used | Mapping |
|---|---|---|
| orders | `Order` | one row per order x SKU (split lines summed); `date` = the order's earliest posted day (lines shipped on later days keep that date, since the template has one date per order); `gross_ex_tax` = product sales + postage + gift-wrap credits; `discount_ex_tax` = −promotional rebates; `tax` = the tax columns + promotional rebates tax + marketplace withheld tax (facilitator tax nets to zero, CALC-113); `settlement_amount` = line total (after fees); `fees_complete` = no |
| refunds | `Refund` | `refund_id` = `AMZ-REFUND\|order\|sku\|day`; `refund_ex_tax`, `tax_reversal` = the negated revenue / tax columns; `returned_quantity` = the report's quantity, `return_condition` PENDING (returned, resalable unknown; no COGS restoration) |
| fees | `Order` + `Refund` fee columns; every other non-`Transfer` line | selling / FBA / other fees per order line (positive on a refund line = reversal); advertising, FBA inventory, voucher, adjustment lines are **store-level fees without an order** (`order_id` and `line_id` blank); `Cost of Advertising` → category Advertising (ad spend, CALC-079) |
| settlements | `Transfer` | `deposit` = −total (money moved to the bank) |

The report's currency comes from its preamble ("All amounts in GBP") and must equal the store
currency. Dates convert from the report's UTC stamps to the store timezone. Prepared rows are
numbered 2.. in file order (one file line can yield several fee rows). Buyer city / postcode
columns are never read. Fee rows carry no settlement link (the order row already does).

Template change: a fees row may leave `order_id` and `line_id` blank together for a store-level
fee; such rows skip the order link check.

Refund and fee rows of a marketplace report whose order is not imported for the store (an
earlier month's order) are **skipped** with a warning instead of failing the file (preview status
`skipped`); upload that month's report as orders, then the file again, to include them. Template
files keep the error. A report whose every refund is of an earlier month has nothing to commit.

### Month-end checklist per Amazon account (owner request 2027-01-02)
To make a store match the seller tool's P&L for a month, upload in this order (one Seller
Central account = one store; Sellerboard comparison of the RPW account, 2027-01-02):

| # | Seller Central report | Upload as | Why |
|---|---|---|---|
| 1 | Orders → Order Reports → All Orders, the month (plus a re-run after month end) | orders | Shipped lines only (`amazon_report.py`); pending orders arrive once shipped, so re-upload the report later for them |
| 2 | Payments → Reports repository → Transaction, Monthly, the same month | fees, then refunds | Selling / FBA / storage / subscription fees and refund lines; fee months with zero sales still carry storage and subscription charges |
| 3 | The same transaction report | settlements | Deposits for reconciliation |

Do not upload the transaction report **as orders** for a store that already has the All Orders
upload of that month: the same order id with settlement-view amounts raises `IMPORT_CONFLICT`
and blocks the file. Keep one orders source per store and month (settlement report when that
is what was loaded first, as for Amazon UK Nov 2026; All Orders otherwise). Fee and refund
rows of orders not imported for the store are skipped with a warning (see above), so upload
orders first.

Not covered by uploads: SKU → product mapping and COGS (Products & COGS; unmapped SKUs leave
COGS null), and cross-currency views (manual FX rate; the store stays in its own currency).

## Validate, then commit
`mode=validate_only` returns the preview (first 100 rows), row errors, warnings and
`can_commit`; it writes nothing. `mode=commit` re-runs the same validation and writes only
when there is no error: identical records already imported are skipped as duplicates, a changed
record under an existing source id is refused (`IMPORT_CONFLICT`: undo the original batch, and
its dependents, before correcting), a file with nothing new is refused (`IMPORT_NOTHING_NEW`).
Closed months of the store are refused (`PERIOD_CLOSED`). Every commit is audited
(`marketplace_upload.committed`).

## What is written
- Orders become ledger orders of the store (one order per `order_id`, one line per row) on the
  store's tax basis; compat Sales = gross - discounts + tax. `shipping` and `overhead` become fee
  events (codes `shipping_charge`, `overhead`); `ads` is ad spend of the store's hidden upload ad
  account (one `spend_source`, CALC-079). `cogs` is kept with the record only - COGS comes from
  Products & COGS batches; unmapped SKUs are reported as a warning.
- Refunds become refund events on the order line (`returned_quantity` > 0 = SELLABLE unless `return_condition` says otherwise).
- Marketplace fees become fee events whose code is the slug of the description; unknown codes
  stay Unclassified and in totals until classified on the fee taxonomy screen (GV-011).
  Advertising fees are ad spend of the upload account.
- Settlements are stored in `ing.settlement` only.
Uploaded facts appear in `/profit/*` and the channel views like any other facts.

## Undo
Administrators only (`users.manage`). Refund and fee batches that reference an orders batch
must be undone first (`IMPORT_DEPENDENTS`). The ledger is append-only: undo posts compensating
facts (orders restated to status `undone` with zeroed lines and excluded by a workspace
inclusion rule `status = undone`; fee reversals; negated refunds; ad spend re-stated) and marks
the batch `undone`; records and audit rows stay. A batch can be undone once; the same file can
be uploaded again afterwards.

## Fee coverage
After all fee files of an account are in, confirm fee coverage on the orders batch (note of
8-1000 characters plus acknowledgement). Any later fee upload or fee undo for the same store
shows the attestation as `superseded`; confirm again.

## Not done by uploads
No stock movements, customer identities, GST computation, IRN / e-invoice, e-way bill or
filing; no FX; no writes to any marketplace. Legal-entity mapping follows the store.
