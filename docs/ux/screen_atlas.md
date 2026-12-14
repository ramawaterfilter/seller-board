# Screen atlas (WP-02)

Generated from `engineering/scope_register.json` (v0.3). All 80 registered
screens; the 10 OMITTED screens keep an atlas row for traceability and have
**no route** in `web/src/routes.ts` (P0: no route for an omitted screen).

| SCR | Name | Route | Domain | Roles | Scope | Owning WP | Release |
| --- | ---- | ----- | ------ | ----- | ----- | --------- | ------- |
| SCR-001 | Login & MFA | `/auth/login` | A | all | IN | - | - |
| SCR-002 | Workspace / account switcher & user settings (2FA, language, demo mode) | `/workspaces` | A | all | IN | - | - |
| SCR-003 | Summary dashboard (all accounts) | `/summary` | B | owner,finance | IN | - | - |
| SCR-010 | Profit dashboard — Tiles | `/profit/tiles` | B | all | IN | - | - |
| SCR-011 | Profit dashboard — tile 'More' P&L popover | `/profit/tiles#more` | B | all | IN | - | - |
| SCR-012 | Profit dashboard — Chart | `/profit/chart` | B | all | IN | - | - |
| SCR-013 | Profit dashboard — P&L table (heatmap, compare) | `/profit/pnl` | B | all | IN | - | - |
| SCR-014 | Profit dashboard — Map | `/profit/map` | B | all | IN | - | - |
| SCR-015 | Profit dashboard — Trends | `/profit/trends` | B | all | IN | - | - |
| SCR-016 | Period picker & tile configuration | `/profit/tiles#period` | B | all | IN | - | - |
| SCR-017 | Order items view & order detail | `/orders` | B | ops,finance | IN | - | - |
| SCR-020 | Products list | `/products` | C | ops,finance | IN | - | - |
| SCR-021 | COGS batch editor (by period / weighted / FIFO) | `/products/{id}/cogs` | C | finance | IN | - | - |
| SCR-022 | Landed-cost elements editor | `/products/{id}/cogs/elements` | C | finance | IN | - | - |
| SCR-023 | Product import/export & multi-product batch | `/products/import` | C | finance | IN | - | - |
| SCR-024 | Bundles / BOM mapping | `/products/bundles` | C | finance | IN | - | - |
| SCR-025 | Recurring COGS feed (Sheets/URL) configuration | `/settings/automation/cogs-feed` | C | admin | IN | - | - |
| SCR-030 | Indirect expenses | `/expenses/indirect` | D | finance | IN | - | - |
| SCR-031 | Variable / tag-based expenses | `/expenses/variable` | D | finance | IN | - | - |
| SCR-032 | Fee taxonomy & unknown fee codes | `/settings/fees` | D | finance | IN | - | - |
| SCR-033 | Shipping / pick-pack / payment-fee profiles | `/settings/shipping-profiles` | D | finance | IN | - | - |
| SCR-034 | Refunds report | `/reports/refunds` | D | finance | IN | - | - |
| SCR-040 | PPC dashboard (portfolio→campaign→ad group→keyword→search term) | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-041 | PPC recommendations (bids, search terms, budgets, isolation) | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-042 | Automation log (repricer writes; completed/pending) | `/automation/log` | E | admin,finance | IN | - | - |
| SCR-043 | External ads & UTM attribution | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-044 | Amazon Attribution | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-045 | Search-term performance | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-046 | Keyword research | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-047 | Automation approval queue (repricer writes: maker-checker, canary, kill switch) | `/automation/approvals` | E | admin | IN | - | - |
| SCR-050 | LTV dashboard | `/customers/ltv` | F | owner,finance | IN | - | - |
| SCR-051 | Cohorts, retention, CAC, payback | `/customers/cohorts` | F | owner,finance | IN | - | - |
| SCR-052 | Repeat customers report | `/reports/repeat` | F | owner,finance | IN | - | - |
| SCR-060 | Inventory planner | `/inventory/planner` | G | ops | IN | - | - |
| SCR-061 | Purchase orders | `/inventory/purchase-orders` | G | ops | IN | - | - |
| SCR-062 | Suppliers | `/inventory/suppliers` | G | ops | IN | - | - |
| SCR-063 | FBA / inbound shipments | `/inventory/shipments` | G | ops | IN | - | - |
| SCR-064 | Stock history & reconciliation | `/inventory/history` | G | ops,finance | IN | - | - |
| SCR-065 | Reseller / sourcing workflow (mobile scan) | `/inventory/sourcing` | G | ops | IN | - | - |
| SCR-070 | Money Back — lost & damaged candidates | `/moneyback/lost-damaged` | H | ops,finance | IN | - | - |
| SCR-071 | Money Back — returns not received / refund without return | `/moneyback/returns` | H | ops,finance | IN | - | - |
| SCR-072 | Money Back — fee changes (weight/dimension) | `/moneyback/fee-changes` | H | ops,finance | IN | - | - |
| SCR-073 | Claim tracker & realized credits | `/moneyback/claims` | H | ops,finance | IN | - | - |
| SCR-074 | Review request campaigns | `— (omitted, no route)` | H | marketing | OMITTED | - | - |
| SCR-075 | Review request orders & eligibility | `— (omitted, no route)` | H | marketing | OMITTED | - | - |
| SCR-076 | Alerts dashboard | `/alerts` | H | all | IN | - | - |
| SCR-077 | Alert settings & routing | `/alerts/settings` | H | admin | IN | - | - |
| SCR-080 | Repricer — strategy profiles & floors | `/pricing/repricer` | I | admin,finance | IN | - | - |
| SCR-081 | Repricer — price history & Buy Box observations | `/pricing/history` | I | finance | IN | - | - |
| SCR-090 | Walmart / eBay / TikTok Shop channel views (same dashboard layout, channel filter) | `/channels/{channel}` | J | all | IN | - | - |
| SCR-091 | Multichannel fulfillment dedup review | `/channels/mcf` | J | finance | IN | - | - |
| SCR-100 | Connectors & credentials | `/settings/connectors` | K | admin | IN | - | - |
| SCR-101 | Account settings: tax (GST/TCS/VAT), calculation logic, retention, other | `/settings/account` | K | admin,finance | IN | - | - |
| SCR-110 | Reports catalogue & export | `/reports` | L | all | IN | - | - |
| SCR-111 | Scheduled reports & private destinations | `/reports/schedules` | L | admin | IN | - | - |
| SCR-112 | Cashflow | `/finance/cashflow` | L | finance | IN | - | - |
| SCR-113 | Accounting export / settlement bridge | `/finance/settlements` | L | finance | IN | - | - |
| SCR-114 | Diagnostics, sync status, data lineage | `/settings/diagnostics` | L | admin | IN | - | - |
| SCR-115 | Users, roles, access by function/product/market | `/settings/users` | A | admin | IN | - | - |
| SCR-116 | Help / glossary / calculation tooltips | `/help` | L | all | IN | - | - |
| SCR-117 | Mobile PWA shell & browser extension panel | `/m` | L | all | IN | - | - |
| SCR-118 | AI explain panel (optional) | `/explain` | L | all | IN | - | - |
| SCR-120 | Unified dashboard (Amazon + Shopify + B2B) — tiles/chart/P&L/trends with channel & account filters | `/unified` | B | all | IN | - | - |
| SCR-121 | Channel & entity mix, consolidation and intercompany elimination | `/unified/mix` | B | owner,finance | IN | - | - |
| SCR-122 | B2B customer master (distributors, dealers, institutions, intercompany) | `/b2b/customers` | M | finance,sales | IN | - | - |
| SCR-123 | B2B invoice entry (manual, mobile-capable) | `/b2b/invoices/new` | M | finance,sales | IN | - | - |
| SCR-124 | B2B invoices & credit notes list | `/b2b/invoices` | M | finance,sales | IN | - | - |
| SCR-125 | B2B receivables & collections (aging, TDS, MSME flag) | `/b2b/receivables` | M | finance | IN | - | - |
| SCR-126 | B2B bulk import (CSV/XLSX) with validation & duplicate check | `/b2b/import` | M | finance | IN | - | - |
| SCR-127 | Salesperson / territory performance | `/b2b/territories` | M | owner,sales | IN | - | - |
| SCR-128 | Tax masters: HSN/GST rates, LUT, e-invoice & e-way bill settings | `/settings/tax-masters` | M | admin,finance | IN | - | - |
| SCR-129 | Calculation lineage drawer ('How is this calculated?') | `/explain/{metric}` | L | all | IN | - | - |
| SCR-130 | Data freshness & completeness bar | `(global)` | L | all | IN | - | - |
| SCR-131 | Targets & budget vs actual | `/targets` | B | owner,finance | IN | - | - |
| SCR-132 | Replenishment due list (cartridge/candle repurchase cycles) | `/customers/replenishment` | F | owner,sales | IN | - | - |
| SCR-133 | Marketing: platform-reported vs attributed (first/last visit) | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-134 | Customer journey detail (order-level attribution) | `— (omitted, no route)` | E | marketing | OMITTED | - | - |
| SCR-135 | Payment fees per gateway | `/settings/payment-fees` | D | finance | IN | - | - |
| SCR-136 | Order inclusion rules, COD/RTO cost settings | `/settings/order-rules` | D | admin,finance | IN | - | - |
| SCR-137 | Product settings: velocity weights, seasonality, lead-time components | `/inventory/products/{id}/settings` | G | ops | IN | - | - |

