# CC-002 — B2B documents for VAT_SELLER entities (UK dealer invoices)

| Field | Value |
|---|---|
| Status | **Decided 2026-12-28 (Owner, chat: "Build UK VAT B2B path"); tax treatment UNVERIFIED until accountant sign-off** |
| Raised | 2026-12-28, owner upload of the UK dealer invoice sheet |
| Work package | WP-31 (B2B), WP-32 (unified P&L), WP-30 (change control) |
| Evidence | Design [../superpowers/specs/2026-12-28-b2b-vat-seller-design.md](../superpowers/specs/2026-12-28-b2b-vat-seller-design.md) |
| Requested by | Owner |

## Why a change request is needed

F-M01..F-M10 (REQ-106..115) describe the Indian GST B2B flow: GSTIN, place of supply, HSN rates,
CGST/SGST/IGST, LUT exports, TDS 194Q, MSME. The owner also invoices UK dealers from the GB legal
entity in GBP with VAT. No feature, requirement or calculation in `engineering/scope_register.json`
covers a B2B document under the `VAT_SELLER` regime (CALC-113 defines the regime enum for
marketplaces only). AGENTS.md rule 14 forbids hard-coding a regime or tax rate, so the path needs
an explicit register entry rather than a workaround.

## Items

| Item | What | Proposed disposition | Notes for the board |
|---|---|---|---|
| 1 | Tax regime per legal entity (`tax.entity_setting.tax_regime`, canonical enum) and an effective-dated VAT rate master (`tax.vat_rate`, maker ≠ checker) | **Adopt** under F-M08 / REQ-113 (tax masters) | No default rate (rule 17); owner enters STD / ZERO codes |
| 2 | B2B invoices and credit notes of a `VAT_SELLER` entity: store currency, one VAT rate per line, no GST state / place of supply / HSN, `supply_type = 'vat'`, VAT in its own columns | **Adopt** under F-M02 / F-M03 (REQ-107, REQ-108, REQ-180) | Indian path unchanged; GV-105..116 untouched; freight follows the principal line (⚠ accountant) |
| 3 | Unified P&L and receivables read B2B facts in the document currency (today assumed INR) | **Adopt** under F-M05 / F-M07 (REQ-110, REQ-112) | Fixes an INR assumption that also affects export invoices |
| 4 | Dealer sheet adapter for SCR-126 (owner's columns: dealer, invoice number, date, SKU, price, quantity, freight rows) with entity, warehouse and tax-code defaults | **Adopt** under F-M04 / REQ-109 | Drafts only; approve / post stay maker ≠ checker |
| 5 | UK VAT return, MTD, reverse charge, OSS, commodity codes | **Out of scope** | Not requested; would be a new feature |

## Decision

| Item | Decision | Decided by | Date | Register change (human, WP-30) |
|---|---|---|---|---|
| 1-4 | Build as designed; tax assumptions (ex-VAT prices, STD rate, April–March FY label, freight rule) stay UNVERIFIED flags until confirmed | Owner (chat) | 2026-12-28 | F-M02 / F-M04 / F-M08 descriptions gain "GST or VAT regime by legal entity"; no new SCR; hours re-estimate pending |
| 5 | Not built | Owner (by omission) | 2026-12-28 | none |
