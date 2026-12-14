# Calculation workbench (REVIEW-CALCULATIONS)

Captured 2026-12-14 from the RAMA workbench mockup (synthetic data). Reference only: the register and specs stay authoritative.

Subtitle: Explore the specification, test scenarios, and capture the next improvement.

![desktop](img/REVIEW-CALCULATIONS-desktop.jpg)

Mobile 390×844: [img/REVIEW-CALCULATIONS-mobile.jpg](img/REVIEW-CALCULATIONS-mobile.jpg)

## Sections
- CALC-001 · Gross sales
- Fixture expected result (reference only)
- Keep the context with the number

## Tables
## Actions
↗ Feedback · Refresh shared records · Storage & migration · CALC-001 Gross sales · CALC-002 Net sales · CALC-003 Marketplace fees (by taxonomy) · CALC-004 Refund cost · CALC-005 COGS — fixed/period · CALC-006 COGS — weighted average · CALC-007 COGS — FIFO with oversold policy · CALC-008 Landed cost per unit · CALC-009 Unsellable return cost · CALC-010 Product gross profit · CALC-011 Contribution before advertising · CALC-012 Contribution after advertising · CALC-013 Management net profit · CALC-015 ROI · CALC-016 ASP · CALC-017 AOV · CALC-018 Conversion (unit session %) · CALC-019 Return rate · CALC-020 Shipping cost (profiles) · CALC-021 Pick & pack · CALC-022 Payment / gateway fee · CALC-023 Cost allocation conservation · CALC-024 Expense recognition schedule · CALC-025 Tax / GST / TCS / withholding treatment · CALC-026 FX conversion · CALC-027 Settlement bridge · CALC-030 TACOS · CALC-031 Real ACOS (product-scoped) · CALC-033 Observed LTV · CALC-034 CAC · CALC-035 Retention / repeat rate · CALC-036 Payback period · CALC-038 Days of cover · CALC-039 Reorder quantity · CALC-040 Inventory movement reconciliation · CALC-041 Price floor & ROI · CALC-043 Alert deduplication · CALC-044 Claim realization · CALC-045 Forecast vs actual · CALC-046 Application TCO · CALC-047 Multichannel dedup · CALC-048 Estimated payout · CALC-053 % Refunds (units basis) · CALC-054 Sellable returns % · CALC-059 Blended ROAS, POAS, MER · CALC-062 Days until next order · CALC-065 Missed profit (stockout) · CALC-066 Profit per unit (product estimate) · CALC-068 Reimbursement gap · CALC-069 FBA fee overcharge estimate · CALC-070 Refund-without-return candidate · CALC-072 SnS revenue penetration · CALC-075 Repricer guardrail envelope · CALC-076 Shopify revenue composition · CALC-078 COGS variants: tiered and % of price · CALC-079 Advertising cost composition · CALC-080 Grade & Resell COGS guard · CALC-081 Presentation FX (compat mode) · CALC-082 Refund booking date policy · CALC-083 Repeat customer (brand-scoped) · CALC-084 Trailing-window LTV set · CALC-085 BSR snapshot & delta · CALC-087 Product master identity & matching · CALC-089 Profit forecast (30 days) · CALC-090 Order inclusion rules · CALC-091 Variable expense bases · CALC-093 B2B taxable value · CALC-094 GST split by place of supply · CALC-095 B2B net sales · CALC-096 B2B COGS & free goods · CALC-097 B2B contribution · CALC-098 Receivables, aging, DSO · CALC-099 Export invoice FX & realisation · CALC-100 B2B dedup & intercompany elimination · CALC-101 Unified consolidation & channel mix · CALC-102 B2B compliance flags (read-only) · CALC-104 RTO / COD cost · CALC-107 Target / budget vs actual · CALC-111 Region attribution for Map view · Calculate · Reset fixture · Run 139 fixture checks

## Fields
Synthetic example GV-001 · Gross sales, tax-inclusive market · Editable input · JSON (use strings for precise decimal amoun

## Related screens
SCR-120, SCR-076, SCR-002, REVIEW-CATALOGUE, MOCK-139

## Visible text
```text
Workspace
›
M14
›
Calculation workbench
Prototype
Calculation workbench
Explore the specification, test scenarios, and capture the next improvement.
M14
↗ Feedback
Shared team storage · user@example.test · Revision 3
Refresh shared records
Storage & migration
The workbench executes synthetic calculation contracts, not live accounting or tax filings. Non-India marketplace mappings and flagged tax rules remain proposed pending review.
CALC-001
Gross sales
CALC-002
Net sales
CALC-003
Marketplace fees (by taxonomy)
CALC-004
Refund cost
CALC-005
COGS — fixed/period
CALC-006
COGS — weighted average
CALC-007
COGS — FIFO with oversold policy
CALC-008
Landed cost per unit
CALC-009
Unsellable return cost
CALC-010
Product gross profit
CALC-011
Contribution before advertising
CALC-012
Contribution after advertising
CALC-013
Management net profit
CALC-014
Margins (gross & net; denominator setting)
CALC-015
ROI
CALC-016
ASP
CALC-017
AOV
CALC-018
Conversion (unit session %)
CALC-019
Return rate
CALC-020
Shipping cost (profiles)
CALC-021
Pick & pack
CALC-022
Payment / gateway fee
CALC-023
Cost allocation conservation
CALC-024
Expense recognition schedule
CALC-025
Tax / GST / TCS / withholding treatment
CALC-026
FX conversion
CALC-027
Settlement bridge
CALC-030
TACOS
CALC-031
Real ACOS (product-scoped)
CALC-033
Observed LTV
CALC-034
CAC
CALC-035
Retention / repeat rate
CALC-036
Payback period
CALC-037
Sales velocity (weighted windows, OOS-adjusted)
CALC-038
Days of cover
CALC-039
Reorder quantity
CALC-040
Inventory movement reconciliation
CALC-041
Price floor & ROI
CALC-043
Alert deduplication
CALC-044
Claim realization
CALC-045
Forecast vs actual
CALC-046
Application TCO
CALC-047
Multichannel dedup
CALC-048
Estimated payout
CALC-050
Sellerboard-compatible gross profit stack (Amazon & Shopify variants)
CALC-051
Sellerboard-compatible net profit & CM reconciliation
CALC-052
Output tax line (VAT/GST/MF-VAT) with completeness check
CALC-053
% Refunds (units basis)
CALC-054
Sellable returns %
CALC-059
Blended ROAS, POAS, MER
CALC-062
Days until next order
CALC-063
Stock value, potential sales, potential profit
CALC-064
Funds needed & sales/profit at risk (PROPOSED)
CALC-065
Missed profit (stockout)
CALC-066
Profit per unit (product estimate)
CALC-067
Fee allocation (inbound by volume/weight; account-level fees by driver)
CALC-068
Reimbursement gap
CALC-069
FBA fee overcharge estimate
CALC-070
Refund-without-return candidate
CALC-071
Lost/damaged candidate (PROPOSED value basis)
CALC-072
SnS revenue penetration
CALC-073
Cashflow running balance & 3-period forecast (PROPOSED)
CALC-075
Repricer guardrail envelope
CALC-076
Shopify revenue composition
CALC-077
Return shipping, return processing, country surcharge
CALC-078
COGS variants: tiered and % of price
CALC-079
Advertising cost composition
CALC-080
Grade & Resell COGS guard
CALC-081
Presentation FX (compat mode)
CALC-082
Refund booking date policy
CALC-083
Repeat customer (brand-scoped)
CALC-084
Trailing-window LTV set
CALC-085
BSR snapshot & delta
CALC-086
PO close → cost batch with freight allocation
CALC-087
Product master identity & matching
CALC-089
Profit forecast (30 days)
CALC-090
Order inclusion rules
CALC-091
Variable expense bases
CALC-092
Location→warehouse mapping & shared stock pools
CALC-093
B2B taxable value
CALC-094
GST split by place of supply
CALC-095
B2B net sales
CALC-096
B2B COGS & free goods
CALC-097
B2B contribution
CALC-098
Receivables, aging, DSO
CALC-099
Export invoice FX & realisation
CALC-100
B2B dedup & intercompany elimination
CALC-101
Unified consolidation & channel mix
CALC-102
B2B compliance flags (read-only)
CALC-103
Commission, price realisation, ECL provision
CALC-104
RTO / COD cost
CALC-105
Actual courier/3PL cost replaces shipping-profile estimate
CALC-106
Replenishment cycle (cartridge/candle) due & repurchase
CALC-107
Target / budget vs actual
CALC-108
Period comparison Δ / Δ% (tiles, P&L compare, YoY, trends)
CALC-109
Amazon shipping & giftwrap charges and chargebacks (PROPOSED mapping)
CALC-110
Intercompany COGS and unrealised-profit-in-stock elimination
CALC-111
Region attribution for Map view
CALC-113
Marketplace tax regime resolution (all Amazon marketplaces)
CALC-114
Channel fee & settlement mapping (Walmart, eBay, TikTok Shop) to compat lines
CALC-001 · Gross sales
Input grain: order_item
M14.01
sum(item_price*qty) shipped/ordered per basis, tax basis per market setting
Synthetic example
GV-001 · Gross sales, tax-inclusive market (IN)
Editable input · JSON (use strings for precise decimal amounts)
Calculate
Reset fixture
Run 139 fixture checks
Fixture expected result (reference only)
Keep the context with the number
Results distinguish zero, unavailable and missing data. Ratio outputs follow each contract’s units. Refer to the source formula and fixture before interpreting percentages.
M14.01 REVIEW-01All · demo and uploaded sources · INR · Shared uploads & feedback
```
