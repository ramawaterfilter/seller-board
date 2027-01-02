# UK dealer sheet import (SCR-126, WP-31, CC-002, REQ-109)

The owner keeps UK dealer invoices in a sheet (`Dealer Name, Invioce Number, Date, Month, SKU,
Category, Selling Price, Quantity, Total, Currency, Month`). Exported as CSV it imports on
`/b2b/import` as **drafts** of the GB entity; approval and posting stay with a second person.
Nothing is sent anywhere; no VAT return, e-invoice or filing is produced.

## One-time setup (owner, in the app; agents never write this data)
1. **Tax masters**: set the GB entity's Tax regime to `VAT (seller registered)` and its VAT number.
   Propose VAT rate `STD` 0.20 (and `ZERO` 0 if dealers are ever invoiced without VAT) effective
   from 2026-04-01; a second user approves. When the rate changes later, propose the new `STD` rate
   from its start date: the open-ended rate ends the day before, and the new one again needs a
   second user (documents dated from then on show VAT as missing until it is approved).
   Add an invoice series for FY `2026-27`, prefix
   `PH/2026-27/`, numbering `external` (the sheet carries the numbers).
2. **Account settings**: a B2B store for the GB entity (channel b2b, market GB, GBP,
   Europe/London). The import refuses the file until it exists (`B2B_STORE_MISSING`).
3. **Customers**: one customer per dealer under the GB entity, type dealer, currency GBP, with the
   legal name (or trade name) spelled exactly as the sheet's `Dealer Name` (case does not matter).
   Unmatched names come back as `UNKNOWN_CUSTOMER` naming the dealer. Dealer names live only in
   `b2b.customer`; never put them in fixtures, docs or task text.
4. **Warehouse**: the warehouse the dealer stock ships from (for example `UK-WH`) must exist.

## Importing
1. Open B2B > Import, choose the GB entity, the warehouse and the tax code (`STD`).
2. Paste or upload the CSV, **Validate rows**. Fix every row error, then **Create drafts**.
3. Approve and post each draft (second person) with its sheet invoice number as `doc_no`.

## How the sheet is read
| Sheet | Draft |
|---|---|
| `Invioce Number`, `Date` on the first row of an invoice | carried down to the blank rows under it until the next number; `external_ref_type = legacy_invoice`, `external_ref` = the number (a number already used by a live invoice is a duplicate, CALC-100) |
| `Date` `7/10/2026` or `22-10-2026` | day-first; `2026-10-07` |
| `SKU`, `Selling Price`, `Quantity` | line with list price before VAT, discount 0, the chosen tax code; `Total` must equal price x quantity within 0.01 (`TOTAL_MISMATCH`) |
| `Shipping Charges` / `Freight Charges` row (no price or quantity) | `freight_charged` of the invoice it follows; a freight row before the first product row, or with a price, is `FREIGHT_ROW` |
| `Currency` | must equal the entity's B2B store currency (`IMPORT_CURRENCY`) |
| `Month`, `Category` | ignored |

Blank rows are skipped; cells starting with `=`, `+` or `@` are refused; files up to 1 MB and
2,000 rows. The same file (SHA-256) is never imported twice.

## Assumptions, UNVERIFIED until the accountant confirms (CC-002)
- Sheet prices are **before VAT** and the standard rate applies: grand total = sheet total x 1.2.
  If dealers are invoiced without VAT, import with a `ZERO` code instead.
- Freight is taxed at the main line's rate.
- UK financial year label April to March (`2026-27`).
