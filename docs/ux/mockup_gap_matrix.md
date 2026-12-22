# Mockup gap matrix

Generated from `engineering/scope_register.json` and the M0 capture in [mockup/](mockup/README.md).
Maps every in-scope screen to the mockup reference, owning work package, replica milestone and
current repo status. Milestones follow the replica plan in
[../knowledge-bank/REPLICA_PLAN.md](../knowledge-bank/REPLICA_PLAN.md). Register wins on conflict.

In-scope screens: 70; captured in mockup: 59. SCR-010 (tiles),
SCR-011 (tile 'More' popover) and SCR-016 (period picker) are part of the Business overview capture
([mockup/SCR-120.md](mockup/SCR-120.md)); repricer and automation screens are not in the mockup (R3/R4).

| Screen | Register name | Route | Mockup | Owning WP | Milestone | Repo status | Features |
|---|---|---|---|---|---|---|---|
| SCR-001 | Login & MFA | `/auth/login` | [yes](mockup/SCR-001.md) | WP-03 R0 | M7 | Built (auth/MFA) | F-A01 |
| SCR-002 | Workspace / account switcher & user settings (2FA, language, demo mode) | `/workspaces` | [yes](mockup/SCR-002.md) | WP-04 R0 | M7 | Built (switcher) | F-A02, F-A07 |
| SCR-003 | Summary dashboard (all accounts) | `/summary` | not in mockup | WP-08 R1 | M4 | Not built | F-A05 |
| SCR-010 | Profit dashboard — Tiles | `/profit/tiles` | not in mockup | WP-08 R1 | M4 | Shell only (no data) | F-A09, F-A11, F-B01, F-B07, F-B09, F-B11, F-B12, F-B17, F-B18, F-E15, F-L10 |
| SCR-011 | Profit dashboard — tile 'More' P&L popover | `/profit/tiles#more` | not in mockup | WP-07 R1 | M3 | Not built | F-B02, F-B13, F-D01, F-D12, F-D17, F-D19 |
| SCR-012 | Profit dashboard — Chart | `/profit/chart` | [yes](mockup/SCR-012.md) | WP-08 R1 | M4 | Not built | F-B03 |
| SCR-013 | Profit dashboard — P&L table (heatmap, compare) | `/profit/pnl` | [yes](mockup/SCR-013.md) | WP-08 R1 | M4 | Not built | F-B04, F-B13, F-B18 |
| SCR-014 | Profit dashboard — Map | `/profit/map` | [yes](mockup/SCR-014.md) | WP-08 R1 | M4 | Not built | F-B06 |
| SCR-015 | Profit dashboard — Trends | `/profit/trends` | [yes](mockup/SCR-015.md) | WP-08 R1 | M4 | Not built | F-B05, F-B18, F-E02 |
| SCR-016 | Period picker & tile configuration | `/profit/tiles#period` | not in mockup | WP-08 R1 | M4 | Not built | F-B01, F-B08 |
| SCR-017 | Order items view & order detail | `/orders` | [yes](mockup/SCR-017.md) | WP-08 R1 | M4 | Not built | F-B07 |
| SCR-020 | Products list | `/products` | [yes](mockup/SCR-020.md) | WP-09 R1 | M5 | Not built | F-C04, F-C10 |
| SCR-021 | COGS batch editor (by period / weighted / FIFO) | `/products/{id}/cogs` | [yes](mockup/SCR-021.md) | WP-09 R1 | M5 | Not built | F-C01, F-C02, F-C04, F-C09, F-C10, F-C12 |
| SCR-022 | Landed-cost elements editor | `/products/{id}/cogs/elements` | [yes](mockup/SCR-022.md) | WP-09 R1 | M5 | Not built | F-C03 |
| SCR-023 | Product import/export & multi-product batch | `/products/import` | [yes](mockup/SCR-023.md) | WP-09 R1 | M5 | Not built | F-C06 |
| SCR-024 | Bundles / BOM mapping | `/products/bundles` | [yes](mockup/SCR-024.md) | WP-09 R1 | M5 | Not built | F-C05 |
| SCR-025 | Recurring COGS feed (Sheets/URL) configuration | `/settings/automation/cogs-feed` | [yes](mockup/SCR-025.md) | WP-09 R1 | M5 | Not built | F-C07 |
| SCR-030 | Indirect expenses | `/expenses/indirect` | [yes](mockup/SCR-030.md) | WP-10 R1 | M5 | Not built | F-D07, F-D10 |
| SCR-031 | Variable / tag-based expenses | `/expenses/variable` | [yes](mockup/SCR-031.md) | WP-10 R1 | M5 | Not built | F-D08 |
| SCR-032 | Fee taxonomy & unknown fee codes | `/settings/fees` | [yes](mockup/SCR-032.md) | WP-07 R1 | M3 | Not built | F-D01, F-D18, F-J06 |
| SCR-033 | Shipping / pick-pack / payment-fee profiles | `/settings/shipping-profiles` | [yes](mockup/SCR-033.md) | WP-13 R1 | M5 | Not built | F-D03, F-D04, F-D05, F-D06, F-D14, F-D16 |
| SCR-034 | Refunds report | `/reports/refunds` | [yes](mockup/SCR-034.md) | WP-07 R1 | M3 | Not built | F-D02 |
| SCR-042 | Automation log (repricer writes; completed/pending) | `/automation/log` | not in mockup | WP-20 R3 | later (R3 writes) | Not built | F-E05 |
| SCR-047 | Automation approval queue (repricer writes: maker-checker, canary, kill switch) | `/automation/approvals` | not in mockup | WP-20 R3 | later (R3 writes) | Not built | F-I02 |
| SCR-050 | LTV dashboard | `/customers/ltv` | [yes](mockup/SCR-050.md) | WP-14 R2 | M6 | Not built | F-F01, F-F05 |
| SCR-051 | Cohorts, retention, CAC, payback | `/customers/cohorts` | [yes](mockup/SCR-051.md) | WP-14 R2 | M6 | Not built | F-F02, F-F04 |
| SCR-052 | Repeat customers report | `/reports/repeat` | [yes](mockup/SCR-052.md) | WP-11 R1 | M7 | Not built | F-F03 |
| SCR-060 | Inventory planner | `/inventory/planner` | [yes](mockup/SCR-060.md) | WP-15 R3 | M6 | Not built | F-A12, F-G01, F-G02, F-G03, F-G09, F-G10, F-G11, F-M09 |
| SCR-061 | Purchase orders | `/inventory/purchase-orders` | [yes](mockup/SCR-061.md) | WP-15 R3 | M6 | Not built | F-C11, F-G04 |
| SCR-062 | Suppliers | `/inventory/suppliers` | [yes](mockup/SCR-062.md) | WP-15 R3 | M6 | Not built | F-G04 |
| SCR-063 | FBA / inbound shipments | `/inventory/shipments` | [yes](mockup/SCR-063.md) | WP-15 R3 | M6 | Not built | F-G05, F-G11 |
| SCR-064 | Stock history & reconciliation | `/inventory/history` | [yes](mockup/SCR-064.md) | WP-15 R3 | M6 | Not built | F-G07 |
| SCR-065 | Reseller / sourcing workflow (mobile scan) | `/inventory/sourcing` | [yes](mockup/SCR-065.md) | WP-24 R5 | later (R5) | Not built | F-G08 |
| SCR-070 | Money Back — lost & damaged candidates | `/moneyback/lost-damaged` | [yes](mockup/SCR-070.md) | WP-16 R3 | M6 | Not built | F-H01, F-H10 |
| SCR-071 | Money Back — returns not received / refund without return | `/moneyback/returns` | [yes](mockup/SCR-071.md) | WP-16 R3 | M6 | Not built | F-H02, F-H10 |
| SCR-072 | Money Back — fee changes (weight/dimension) | `/moneyback/fee-changes` | [yes](mockup/SCR-072.md) | WP-16 R3 | M6 | Not built | F-H03, F-H10 |
| SCR-073 | Claim tracker & realized credits | `/moneyback/claims` | [yes](mockup/SCR-073.md) | WP-16 R3 | M6 | Not built | F-H04 |
| SCR-076 | Alerts dashboard | `/alerts` | [yes](mockup/SCR-076.md) | WP-17 R3 | M6 | Not built | F-C08, F-H06, F-H11 |
| SCR-077 | Alert settings & routing | `/alerts/settings` | [yes](mockup/SCR-077.md) | WP-17 R3 | M6 | Not built | F-H06, F-H07 |
| SCR-080 | Repricer — strategy profiles & floors | `/pricing/repricer` | not in mockup | WP-22 R4 | later (R4, conditional) | Not built | F-I01, F-I02 |
| SCR-081 | Repricer — price history & Buy Box observations | `/pricing/history` | not in mockup | WP-22 R4 | later (R4, conditional) | Not built | F-I03 |
| SCR-090 | Walmart / eBay / TikTok Shop channel views (same dashboard layout, channel filter) | `/channels/{channel}` | [yes](mockup/SCR-090.md) | WP-23 R2 | deferred (mockup: manual uploads) | Not built | F-B10, F-J01, F-J02, F-J03, F-J06, F-J07, F-J09 |
| SCR-091 | Multichannel fulfillment dedup review | `/channels/mcf` | not in mockup | WP-13 R1 | M5 | Not built | F-J04 |
| SCR-100 | Connectors & credentials | `/settings/connectors` | [yes](mockup/SCR-100.md) | WP-23 R2 | deferred (mockup: manual uploads) | Partial (Shopify connections) | F-J05, F-J09, F-K01, F-K02, F-K05, F-K06, F-K07, F-K08, F-K09, F-K11, F-K16, F-K17, F-K18, F-K19, F-K20, F-K21, F-K22, F-K23, F-K25, F-K27, F-K28, F-K29, F-K30, F-K31 |
| SCR-101 | Account settings: tax (GST/TCS/VAT), calculation logic, retention, other | `/settings/account` | [yes](mockup/SCR-101.md) | WP-07 R1 | M3 | Partial (workspace, stores, entities, brands) | F-A03, F-A04, F-A08, F-A11, F-A12, F-C02, F-D04, F-D05, F-D09, F-D11, F-G06, F-J04, F-L11 |
| SCR-110 | Reports catalogue & export | `/reports` | [yes](mockup/SCR-110.md) | WP-11 R1 | M7 | Not built | F-J08, F-L01, F-L03 |
| SCR-111 | Scheduled reports & private destinations | `/reports/schedules` | [yes](mockup/SCR-111.md) | WP-11 R1 | M7 | Not built | F-L02 |
| SCR-112 | Cashflow | `/finance/cashflow` | [yes](mockup/SCR-112.md) | WP-25 R5 | M7 | Not built | F-L04 |
| SCR-113 | Accounting export / settlement bridge | `/finance/settlements` | [yes](mockup/SCR-113.md) | WP-25 R5 | M7 | Not built | F-L04, F-L05 |
| SCR-114 | Diagnostics, sync status, data lineage | `/settings/diagnostics` | [yes](mockup/SCR-114.md) | WP-34 R1 | M4 | Not built | F-B16, F-L07 |
| SCR-115 | Users, roles, access by function/product/market | `/settings/users` | [yes](mockup/SCR-115.md) | WP-04 R0 | M7 | Built (users, invitations) | F-A03, F-A06 |
| SCR-116 | Help / glossary / calculation tooltips | `/help` | [yes](mockup/SCR-116.md) | WP-08 R1 | M4 | Not built | F-L06 |
| SCR-117 | Mobile PWA shell & browser extension panel | `/m` | [yes](mockup/SCR-117.md) | WP-24 R5 | later (R5) | Not built | F-L08, F-L09 |
| SCR-118 | AI explain panel (optional) | `/explain` | [yes](mockup/SCR-118.md) | WP-26 R5 | later (R5, optional) | Not built | F-L12 |
| SCR-120 | Unified dashboard (Amazon + Shopify + B2B) — tiles/chart/P&L/trends with channel & account filters | `/unified` | [yes](mockup/SCR-120.md) | WP-32 R1 | M4 | Shell only (no data) | F-B12, F-D12, F-D19, F-E15, F-M07 |
| SCR-121 | Channel & entity mix, consolidation and intercompany elimination | `/unified/mix` | not in mockup | WP-32 R1 | M4 | Not built | F-M07 |
| SCR-122 | B2B customer master (distributors, dealers, institutions, intercompany) | `/b2b/customers` | [yes](mockup/SCR-122.md) | WP-31 R1 | M8 | Not built | F-M01, F-M11 |
| SCR-123 | B2B invoice entry (manual, mobile-capable) | `/b2b/invoices/new` | [yes](mockup/SCR-123.md) | WP-31 R1 | M8 | Not built | F-M02, F-M06 |
| SCR-124 | B2B invoices & credit notes list | `/b2b/invoices` | [yes](mockup/SCR-124.md) | WP-31 R1 | M8 | Not built | F-M03 |
| SCR-125 | B2B receivables & collections (aging, TDS, MSME flag) | `/b2b/receivables` | [yes](mockup/SCR-125.md) | WP-31 R1 | M8 | Not built | F-M05 |
| SCR-126 | B2B bulk import (CSV/XLSX) with validation & duplicate check | `/b2b/import` | [yes](mockup/SCR-126.md) | WP-31 R1 | M8 | Not built | F-M04 |
| SCR-127 | Salesperson / territory performance | `/b2b/territories` | [yes](mockup/SCR-127.md) | WP-32 R1 | M4 | Not built | F-M07, F-M10 |
| SCR-128 | Tax masters: HSN/GST rates, LUT, e-invoice & e-way bill settings | `/settings/tax-masters` | [yes](mockup/SCR-128.md) | WP-31 R1 | M8 | Not built | F-M08 |
| SCR-129 | Calculation lineage drawer ('How is this calculated?') | `/explain/{metric}` | [yes](mockup/SCR-129.md) | WP-34 R1 | M4 | Not built | F-B14 |
| SCR-130 | Data freshness & completeness bar | `(global)` | [yes](mockup/SCR-130.md) | WP-34 R1 | M4 | Not built | F-B14 |
| SCR-131 | Targets & budget vs actual | `/targets` | not in mockup | WP-36 R2 | M3 | Not built | F-B15 |
| SCR-132 | Replenishment due list (cartridge/candle repurchase cycles) | `/customers/replenishment` | [yes](mockup/SCR-132.md) | WP-14 R2 | M6 | Not built | F-F06 |
| SCR-135 | Payment fees per gateway | `/settings/payment-fees` | [yes](mockup/SCR-135.md) | WP-35 R1 | M5 | Not built | F-D13 |
| SCR-136 | Order inclusion rules, COD/RTO cost settings | `/settings/order-rules` | [yes](mockup/SCR-136.md) | WP-35 R1 | M5 | Not built | F-D15, F-D16 |
| SCR-137 | Product settings: velocity weights, seasonality, lead-time components | `/inventory/products/{id}/settings` | [yes](mockup/SCR-137.md) | WP-15 R3 | M6 | Not built | F-G09 |

## Mockup screens outside the register

Need change control (CC-001, [../governance/CC-001_mockup_extra_screens.md](../governance/CC-001_mockup_extra_screens.md)) before any build work.

| Screen | Description | Route | Mockup | Owning WP | Milestone | Status | Features |
|---|---|---|---|---|---|---|---|
| SCR-138 | Amazon / Walmart manual uploads (validate, duplicate check, undo, settlement reconciliation) | `/channels/uploads` | [yes](mockup/MOCK-138.md) | WP-23 R2 | CC-001 item 1 adopted 2026-12-22 | In progress | F-J06 |
| MOCK-139 | Shared storage & migration (mockup storage artefact) | — | [yes](mockup/MOCK-139.md) | WP-03 | M7 as backup/export | Replaced by our Postgres storage | — |
| REVIEW-* | Module catalogue, scenario lab, calculation workbench, module feedback | — | [yes](mockup/REVIEW-CATALOGUE.md) | none | M10 after CC-001 | Blocked: not in register | — |

