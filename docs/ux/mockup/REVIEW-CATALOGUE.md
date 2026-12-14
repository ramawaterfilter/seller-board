# Module catalogue (REVIEW-CATALOGUE)

Captured 2026-12-14 from the RAMA workbench mockup (synthetic data). Reference only: the register and specs stay authoritative.

Subtitle: Explore the specification, test scenarios, and capture the next improvement.

![desktop](img/REVIEW-CATALOGUE-desktop.jpg)

Mobile 390×844: [img/REVIEW-CATALOGUE-mobile.jpg](img/REVIEW-CATALOGUE-mobile.jpg)

## Sections
- Implementation review · December 2026
- Access & workspace
- Profit dashboards & consolidation
- Products & COGS
- Fees, expenses, shipping & tax
- Spend metrics & automation history
- Customer economics & replenishment
- Inventory & supply
- Money Back & exceptions
- Pricing & repricer
- Marketplace channels & deduplication
- Connectors & account settings
- Reports, finance & platform
- B2B sales & receivables
- Scenario lab & module feedback
- Function register · stable IDs

## Tables
### Table 1
Columns: Module | Where to review | Implemented behaviour | Simulation / remaining boundary
- M02 | Profit dashboards & consolidation | Period tiles, selectable metrics, expandable P&L, day/week/month comparisons, charts, product trend forecasts, product groups, currency scenarios and regional map. | Synthetic and uploaded facts; missing costs remain unavailable. Forecasts are run-rate scenarios. Currency uses a supplied rate, not live FX.
- M03 | Products & COGS | Cost methods, product attributes, tags, shipping assignments, filtering, cost history, previews, restore and CSV/XLSX import. | Reporting cost policies apply to synthetic facts. Posted B2B snapshots and marketplace uploads retain their recorded costs. FIFO does not run a live warehouse ledger.
- M04 | Fees, expenses, shipping & tax | Shipping bands with mixed-order Sum/Highest, pick-and-pack, gateway fees, recurring/variable expenses, RTO handling and full-source allocation before report filters. | Draft policies need Preview and Apply. Actual-source precedence requires actual values. Tax settings are scenarios, not tax filing or compliance certification.

### Table 2
Columns: Module / function | Functionality | Release | Scope | Screens | Review
- M01 / M01.01 F-A01 | Login with MFA (authenticator app, e-mail), session policy | R0 Native ChatGPT sign-in identifies visitors; RAMA membership and module permissions authorize access. Custom MFA remains a roadmap requirement. | IN | SCR-001 | Details
- M01 / M01.02 F-A02 | Multi-workspace / multi-account switcher | R0 | IN | SCR-002 | Details
- M01 / M01.03 F-A03 | Legal entities, brands, stores, marketplaces, warehouses config | R0 | IN | SCR-115,SCR-101 | Details

## Actions
↗ Feedback · Refresh shared records · Storage & migration · Download module list · Source conflicts · 13 · Explore module → · Add feedback · Details

## Fields


## Related screens
SCR-120, SCR-076, SCR-002, REVIEW-CATALOGUE, MOCK-139

## Visible text
```text
Workspace
›
M14
›
Module catalogue
Prototype
Module catalogue
Explore the specification, test scenarios, and capture the next improvement.
M14
↗ Feedback
Shared team storage · user@example.test · Revision 3
Refresh shared records
Storage & migration
Implementation review · December 2026
Download implementation register
Use this alongside the original function register below. The workbench provides interactive calculation and workflow simulations; source release labels do not mean production acceptance. Marketing remains excluded and Amazon/Walmart remain manual.
To review a cost change: choose a module, edit its reporting policy draft, preview the impact, apply it, then inspect M02 and M12 with the same filters. Restore the previous revision to undo the policy.
Module	Where to review	Implemented behaviour	Simulation / remaining boundary
M02	Profit dashboards & consolidation	Period tiles, selectable metrics, expandable P&L, day/week/month comparisons, charts, product trend forecasts, product groups, currency scenarios and regional map.	Synthetic and uploaded facts; missing costs remain unavailable. Forecasts are run-rate scenarios. Currency uses a supplied rate, not live FX.
M03	Products & COGS	Cost methods, product attributes, tags, shipping assignments, filtering, cost history, previews, restore and CSV/XLSX import.	Reporting cost policies apply to synthetic facts. Posted B2B snapshots and marketplace uploads retain their recorded costs. FIFO does not run a live warehouse ledger.
M04	Fees, expenses, shipping & tax	Shipping bands with mixed-order Sum/Highest, pick-and-pack, gateway fees, recurring/variable expenses, RTO handling and full-source allocation before report filters.	Draft policies need Preview and Apply. Actual-source precedence requires actual values. Tax settings are scenarios, not tax filing or compliance certification.
M06	Customer economics	Customer windows, new/repeat buyers, cohorts, repeat intervals, observed LTV, replenishment and filtered exports.	History coverage limits lifetime measures. CAC and payback require supplied spend evidence; no campaign attribution or marketing automation.
M07	Inventory planning	Location allocations, valuation, available/reserved/ordered stock, demand assumptions, forecast, missed profit and next-order planning.	Browser-local stock and planning. Location filters identify stocked products; demand is not invented per warehouse. Physical stock remains unconnected.
M10	Manual marketplaces	Validated Amazon/Walmart uploads, duplicate checks, reconciliation, history and shared reporting.	No Amazon/Walmart account connection, automatic retrieval or marketplace write. Uploaded costs are not silently overwritten by synthetic policies.
M12	Reports & exports	CSV/JSON/XLSX, selected columns, grouping, matching buyer filters, report presets, run history and schema/data-dictionary bundles.	Schedule dates, delivery and link renewal are previews only. Recorded stock history is incomplete when movements are absent. No email is sent.
M13	B2B sales & receivables	Buyer-filtered invoices, receipts, partial credits, debit notes, freight, invoice/collected commissions, free goods, aging, DSO/ECL assumptions and tax-readiness details.	Operational records are personal-browser simulations. Compliance flags, export/LUT evidence and integration handoffs require product review; no government filing or accounting connection.
M01 / M14	Access, uploads & feedback	Existing shared uploads, feedback, browser migration, recovery copies and module access are retained.	Shared data remains distinct from personal operational simulations. Users must migrate legacy feedback from each browser; unopened browser copies cannot be read centrally.
M05 / M09 / M11	Excluded & disconnected services	Recorded advertising spend may contribute to profit. Existing roadmap references remain visible for context.	Marketing campaigns, campaign automation and repricer writes remain excluded/deferred. Shopify and external services remain simulated until an authorized live integration is implemented.
M12	Conditional platform capabilities	Responsive layout, theme, currency formatting, manifest and safe offline reconnect page.	Offline analytics caching, push, browser extension and optional AI connector remain conditional roadmap items. The offline shell does not cache account records.
Current phase: Shopify + B2B. Amazon/Walmart account connections and repricer automation are deferred. M10.10 adds manual uploads. Original SOW releases below remain roadmap references, not live capabilities.
Numbered modules
14
13 SOW domains + product review
SOW screens
72
Original scope + uploads and shared storage
In-scope features
147
Active SOW and added team functions
Calculation contracts
100
139 active synthetic fixtures
All modules
M01 · Access & workspace
M02 · Profit dashboards & consolidation
M03 · Products & COGS
M04 · Fees, expenses, shipping & tax
M05 · Spend metrics & automation history
M06 · Customer economics & replenishment
M07 · Inventory & supply
M08 · Money Back & exceptions
M09 · Pricing & repricer
M10 · Marketplace channels & deduplication
M11 · Connectors & account settings
M12 · Reports, finance & platform
M13 · B2B sales & receivables
M14 · Scenario lab & module feedback
Download module list
Source conflicts · 13
M01
SOW domain A
Access & workspace
12 active functions · 4 primary screens
Explore module →
Add feedback
M02
SOW domain B
Profit dashboards & consolidation
18 active functions · 12 primary screens
Explore module →
Add feedback
M03
SOW domain C
Products & COGS
12 active functions · 6 primary screens
Explore module →
Add feedback
M04
SOW domain D
Fees, expenses, shipping & tax
19 active functions · 7 primary screens
Explore module →
Add feedback
M05
SOW domain E
Spend metrics & automation history
3 active functions · 2 primary screens
Explore module →
Add feedback
M06
SOW domain F
Customer economics & replenishment
6 active functions · 4 primary screens
Explore module →
Add feedback
M07
SOW domain G
Inventory & supply
11 active functions · 7 primary screens
Explore module →
Add feedback
M08
SOW domain H
Money Back & exceptions
8 active functions · 6 primary screens
Explore module →
Add feedback
M09
SOW domain I
Pricing & repricer
3 active functions · 2 primary screens
Explore module →
Add feedback
M10
SOW domain J
Marketplace channels & deduplication
10 active functions · 3 primary screens
Explore module →
Add feedback
M11
SOW domain K
Connectors & account settings
22 active functions · 2 primary screens
Explore module →
Add feedback
M12
SOW domain L
Reports, finance & platform
12 active functions · 10 primary screens
Explore module →
Add feedback
M13
SOW domain M
B2B sales & receivables
11 active functions · 7 primary screens
Explore module →
Add feedback
M14
User-requested
Scenario lab & module feedback
3 active functions · 0 primary screens + review tools
Explore module →
Add feedback
Function register · stable IDs
Source requirements remain unaccepted
Module / function	Functionality	Release	Scope	Screens	Review
M01 / M01.01
F-A01
	
Login with MFA (authenticator app, e-mail), session policy
	R0
Native ChatGPT sign-in identifies visitors; RAMA membership and module permissions authorize access. Custom MFA remains a roadmap requirement.
	IN	
SCR-001
	Details
M01 / M01.02
F-A02
	
Multi-workspace / multi-account switcher
	R0	IN	
SCR-002
	Details
M01 / M01.03
F-A03
	
Legal entities, brands, stores, marketplaces, warehouses config
	R0	IN	
SCR-115,SCR-101
	Details
M01 / M01.04
F-A04
	
Currencies, timezones, target periods per store
	R0	IN	
SCR-101
	Details
M01 / M01.05
F-A05
	
Summary dashboard across accounts
	R2	IN	
SCR-003
	Details
M01 / M01.06
F-A06
	
User invitations & roles by function/product/market
	R0
Live User Management: administrators manage named users, module view/edit access, feedback and upload permissions. Site invitations remain a separate hosting setting.
	IN	
SCR-115
	Details
M01 / M01.07
F-A07
	
Safe demo mode (synthetic data)
	R0	IN	
SCR-002
	Details
M01 / M01.08
F-A08
	
Data retention & lifecycle settings
	R0	IN	
SCR-101
	Details
M01 / M01.09
F-A09
	
Personalization: dark/light, remembered views, column pickers
	R1	IN	
SCR-010
	Details
M01 / M01.10
F-A10
	
Vendor SaaS billing / subscription
	—	NA	
	Details
M01 / M01.11
F-A11
	
All Amazon marketplaces (NA, EU, FE regions — e.g. US, CA, MX, BR, UK, IE, DE, FR, IT, ES, NL, BE, PL, SE, TR, AE, SA, EG, IN, JP, AU, SG, ZA): marketplace master with currency, timezone, tax regime and fee codes; 'All marketplaces' selector
	R2	IN	
SCR-101,SCR-010
	Details
M01 / M01.12
F-A12
	
Amazon cross-border fulfilment: Pan-EU / EFN and Remote Fulfillment fee codes, pooled FBA stock across marketplaces, stock-transfer flags for VAT
	R2	IN	
SCR-101,SCR-060
	Details
M01 / M01.13
USER-SHARED-STORAGE
	
Shared team storage, preserved browser migration and recovery backups
	Team storage
Live shared uploads and feedback; original browser records preserved. Per-module access checked server-side.
	IN	
MOCK-139
	Details
M02 / M02.01
F-B01
	
Profit tiles Today/Yesterday/MTD/Forecast/Last month with comparisons
	R1	IN	
SCR-010,SCR-016
	Details
M02 / M02.02
F-B02
	
Tile 'More' P&L drilldown (expandable lines, fee breakdown)
	R1	IN	
SCR-011
	Details
M02 / M02.03
F-B03
	
Chart view (units/ads/refunds/net profit) with configuration
	R1	IN	
SCR-012
	Details
M02 / M02.04
F-B04
	
P&L table by day/month with heatmap and compare/YoY
	R1	IN	
SCR-013
	Details
M02 / M02.05
F-B05
	
Trends per product per metric with forecast column
	R1	IN	
SCR-015
	Details
M02 / M02.06
F-B06
	
Map / region view (sales, stock)
	R2	IN	
SCR-014
	Details
M02 / M02.07
F-B07
	
Products/Order-items tables with group-by, search, sort, column picker, export
	R1	IN	
SCR-010,SCR-017
	Details
M02 / M02.08
F-B08
	
Custom dashboard tiles (up to 8 metrics)
	R1	IN	
SCR-016
	Details
M02 / M02.09
F-B09
	
Targets, ASP, AOV, sessions/conversion, payout estimate
	R1	IN	
SCR-010
	Details
M02 / M02.10
F-B10
	
Amazon / Shopify / other-channel dashboard views
	R2	IN	
SCR-090
	Details
M02 / M02.11
F-B11
	
Dashboard currency switch
	R2	IN	
SCR-010
	Details
M02 / M02.12
F-B12
	
Unified dashboard: Amazon + Shopify + B2B in one tiles/chart/P&L/trends view with channel, account and entity filters
	R1	IN	
SCR-120,SCR-010
	Details
M02 / M02.13
F-B13
	
Sellerboard-compatible P&L mode (same line names, order and definitions) with contribution-margin toggle
	R1	IN	
SCR-011,SCR-013
	Details
M02 / M02.14
F-B14
	
Calculation lineage drawer and data freshness/completeness indicators
	R1	IN	
SCR-129,SCR-130
	Details
M02 / M02.15
F-B15
	
Targets and budget vs actual by channel/entity
	R2	IN	
SCR-131
	Details
M02 / M02.16
F-B16
	
Parallel-run reconciliation against Sellerboard exports during migration
	R1	IN	
SCR-114
	Details
M02 / M02.17
F-B17
	
SnS penetration and BSR snapshot
	R1	IN	
SCR-010
	Details
M02 / M02.18
F-B18
	
Period comparisons (Δ, Δ%, previous period, YoY) on tiles, P&L and trends
	R1	IN	
SCR-010,SCR-013,SCR-015
	Details
M03 / M03.01
F-C01
	
COGS policies: fixed, percentage, by period, batch, FIFO, weighted average
	R1	IN	
SCR-021
	Details
M03 / M03.02
F-C02
	
FIFO oversold policy (last batch / zero / fixed) + alert
	R1	IN	
SCR-021,SCR-101
	Details
M03 / M03.03
F-C03
	
Landed-cost elements per batch
	R1	IN	
SCR-022
	Details
M03 / M03.04
F-C04
	
SKU/ASIN/variant mapping, multi-channel COGS tab
	R1	IN	
SCR-020,SCR-021
	Details
M03 / M03.05
F-C05
	
Bundles / BOM
	R2	IN	
SCR-024
	Details
M03 / M03.06
F-C06
	
COGS import/export (CSV/XLSX), multi-product batch
	R1	IN	
SCR-023
	Details
M03 / M03.07
F-C07
	
Recurring COGS feed from Google Sheets / URL (daily)
	R1	IN	
SCR-025
	Details
M03 / M03.08
F-C08
	
Missing/zero COGS detection and alert
	R1	IN	
SCR-076
	Details
M03 / M03.09
F-C09
	
Cost-change history, preview, closed-period effect
	R1	IN	
SCR-021
	Details
M03 / M03.10
F-C10
	
COGS variants: tiered quantity cost, % of list/selling price, shared COGS master across channels
	R1	IN	
SCR-021,SCR-020
	Details
M03 / M03.11
F-C11
	
Closing a purchase order creates a cost batch with freight allocation
	R3	IN	
SCR-061
	Details
M03 / M03.12
F-C12
	
Grade & Resell COGS double-count guard
	R1	IN	
SCR-021
	Details
M04 / M04.01
F-D01
	
Marketplace fee taxonomy incl. India-specific (TDS, affordability, technology, closing) & unknown codes
	R1	IN	
SCR-032,SCR-011
	Details
M04 / M04.02
F-D02
	
Refunds: partial, refund-without-return, unsellable, fee/tax reversals
	R1	IN	
SCR-034
	Details
M04 / M04.03
F-D03
	
Actual vs estimated shipping; ShipStation actuals
	R1	IN	
SCR-033
	Details
M04 / M04.04
F-D04
	
Shipping profiles (zones/weight/value/units); highest-vs-sum mixed orders
	R1	IN	
SCR-033,SCR-101
	Details
M04 / M04.05
F-D05
	
Pick & pack per order/item, first-X-items rate
	R1	IN	
SCR-033,SCR-101
	Details
M04 / M04.06
F-D06
	
Gateway / POS / payment fees
	R1	IN	
SCR-033
	Details
M04 / M04.07
F-D07
	
Indirect expenses: one-off/recurring/daily; multi-marketplace; tag/SKU
	R1	IN	
SCR-030
	Details
M04 / M04.08
F-D08
	
Variable / tag-based expenses with conditions and validity
	R1	IN	
SCR-031
	Details
M04 / M04.09
F-D09
	
Fee amortization (daily) for storage/inbound/removal etc.
	R1	IN	
SCR-101
	Details
M04 / M04.10
F-D10
	
Cross-market allocations & conservation
	R1	IN	
SCR-030
	Details
M04 / M04.11
F-D11
	
GST/TCS/VAT recoverability & marketplace-facilitator split
	R1	IN	
SCR-101
	Details
M04 / M04.12
F-D12
	
Shopify revenue composition: gross sales, discounts, shipping charged, refunds, tips, chargebacks, gift cards
	R1	IN	
SCR-011,SCR-120
	Details
M04 / M04.13
F-D13
	
Payment fees per gateway (platform fee + gateway % + fixed; Auto actual)
	R1	IN	
SCR-135
	Details
M04 / M04.14
F-D14
	
Return shipping, return processing and country surcharge
	R1	IN	
SCR-033
	Details
M04 / M04.15
F-D15
	
Order inclusion rules (status/channel/tag) and COD/RTO cost handling
	R1	IN	
SCR-136
	Details
M04 / M04.16
F-D16
	
Actual courier/3PL fulfilment cost import replacing profile estimates
	R1	CONDITIONAL	
SCR-033,SCR-136
	Details
M04 / M04.17
F-D17
	
Advertising cost composition incl. flagged expenses and local GST on ads
	R1	IN	
SCR-011
	Details
M04 / M04.18
F-D18
	
Fee allocation: inbound by volume/weight; account-level fees by driver
	R1	IN	
SCR-032
	Details
M04 / M04.19
F-D19
	
Ad-spend in R1 profit: Amazon Ads, Google and Meta spend read for the compat Advertising line, blended ROAS/POAS and variable-expense bases
	R1	IN	
SCR-011,SCR-120
	Details
M05 / M05.01
F-E01
	
PPC dashboard portfolio→campaign→ad group→keyword→search term with profit & break-even ACOS
	R4	OMITTED	
SCR-040
	Details
M05 / M05.02
F-E02
	
Real ACOS / TACOS product-scoped on trends
	R1	IN	
SCR-015
	Details
M05 / M05.03
F-E03
	
Bid recommendations, harvesting, negatives, budget adjustments, isolation
	R4	OMITTED	
SCR-041
	Details
M05 / M05.04
F-E04
	
Automation: manual approval / autopilot; day parting (beta)
	R4	OMITTED	
SCR-047,SCR-042
	Details
M05 / M05.05
F-E05
	
Automation log completed/pending (repricer writes only)
	R4	IN	
SCR-042
	Details
M05 / M05.06
F-E06
	
External ads (Google/Meta/TikTok/Snap/Pinterest/Taboola) spend + UTM/session attribution
	R5	OMITTED	
SCR-043
	Details
M05 / M05.07
F-E07
	
Amazon Attribution external traffic
	R2	OMITTED	
SCR-044
	Details
M05 / M05.08
F-E08
	
Search-term performance (Brand Analytics)
	R4	OMITTED	
SCR-045
	Details
M05 / M05.09
F-E09
	
Keyword research
	R4	OMITTED	
SCR-046
	Details
M05 / M05.10
F-E10
	
Product/ad mapping & organic vs paid split
	R4	OMITTED	
SCR-040
	Details
M05 / M05.11
F-E11
	
First-party cookie / Shopify customerJourneySummary attribution
	R2	OMITTED	
SCR-043
	Details
M05 / M05.12
F-E12
	
Dual attribution: platform-reported vs first/last-visit attributed, customer journey
	R2	OMITTED	
SCR-133,SCR-134
	Details
M05 / M05.13
F-E13
	
PPC profit, unit metrics and break-even bid
	R4	OMITTED	
SCR-040
	Details
M05 / M05.14
F-E14
	
Day parting (heatmap read; bid writes conditional)
	R4	OMITTED	
SCR-041,SCR-047
	De
```
