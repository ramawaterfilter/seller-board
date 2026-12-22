// Generated from engineering/scope_register.json (v0.3) for WP-02.
// Do not hand-edit: regenerate when the register changes (WP-30).
// OMITTED screens are deliberately absent - a route for an omitted
// screen is a P0 violation (root AGENTS.md).

export interface RouteEntry {
  path: string;
  roles: string[];
  domain: string;
  name: string;
}

export type ScreenId = 'SCR-001' | 'SCR-002' | 'SCR-003' | 'SCR-010' | 'SCR-011' | 'SCR-012' | 'SCR-013' | 'SCR-014' | 'SCR-015' | 'SCR-016' | 'SCR-017' | 'SCR-020' | 'SCR-021' | 'SCR-022' | 'SCR-023' | 'SCR-024' | 'SCR-025' | 'SCR-030' | 'SCR-031' | 'SCR-032' | 'SCR-033' | 'SCR-034' | 'SCR-042' | 'SCR-047' | 'SCR-050' | 'SCR-051' | 'SCR-052' | 'SCR-060' | 'SCR-061' | 'SCR-062' | 'SCR-063' | 'SCR-064' | 'SCR-065' | 'SCR-070' | 'SCR-071' | 'SCR-072' | 'SCR-073' | 'SCR-076' | 'SCR-077' | 'SCR-080' | 'SCR-081' | 'SCR-090' | 'SCR-091' | 'SCR-100' | 'SCR-101' | 'SCR-110' | 'SCR-111' | 'SCR-112' | 'SCR-113' | 'SCR-114' | 'SCR-115' | 'SCR-116' | 'SCR-117' | 'SCR-118' | 'SCR-120' | 'SCR-121' | 'SCR-122' | 'SCR-123' | 'SCR-124' | 'SCR-125' | 'SCR-126' | 'SCR-127' | 'SCR-128' | 'SCR-129' | 'SCR-130' | 'SCR-131' | 'SCR-132' | 'SCR-135' | 'SCR-136' | 'SCR-137' | 'SCR-138';

export const ROUTES: Record<ScreenId, RouteEntry> = {
  'SCR-001': { path: '/auth/login', roles: ['all'], domain: 'A', name: 'Login & MFA' },
  'SCR-002': { path: '/workspaces', roles: ['all'], domain: 'A', name: 'Workspace / account switcher & user settings (2FA, language, demo mode)' },
  'SCR-003': { path: '/summary', roles: ['owner', 'finance'], domain: 'B', name: 'Summary dashboard (all accounts)' },
  'SCR-010': { path: '/profit/tiles', roles: ['all'], domain: 'B', name: 'Profit dashboard — Tiles' },
  'SCR-011': { path: '/profit/tiles#more', roles: ['all'], domain: 'B', name: 'Profit dashboard — tile \'More\' P&L popover' },
  'SCR-012': { path: '/profit/chart', roles: ['all'], domain: 'B', name: 'Profit dashboard — Chart' },
  'SCR-013': { path: '/profit/pnl', roles: ['all'], domain: 'B', name: 'Profit dashboard — P&L table (heatmap, compare)' },
  'SCR-014': { path: '/profit/map', roles: ['all'], domain: 'B', name: 'Profit dashboard — Map' },
  'SCR-015': { path: '/profit/trends', roles: ['all'], domain: 'B', name: 'Profit dashboard — Trends' },
  'SCR-016': { path: '/profit/tiles#period', roles: ['all'], domain: 'B', name: 'Period picker & tile configuration' },
  'SCR-017': { path: '/orders', roles: ['ops', 'finance'], domain: 'B', name: 'Order items view & order detail' },
  'SCR-020': { path: '/products', roles: ['ops', 'finance'], domain: 'C', name: 'Products list' },
  'SCR-021': { path: '/products/{id}/cogs', roles: ['finance'], domain: 'C', name: 'COGS batch editor (by period / weighted / FIFO)' },
  'SCR-022': { path: '/products/{id}/cogs/elements', roles: ['finance'], domain: 'C', name: 'Landed-cost elements editor' },
  'SCR-023': { path: '/products/import', roles: ['finance'], domain: 'C', name: 'Product import/export & multi-product batch' },
  'SCR-024': { path: '/products/bundles', roles: ['finance'], domain: 'C', name: 'Bundles / BOM mapping' },
  'SCR-025': { path: '/settings/automation/cogs-feed', roles: ['admin'], domain: 'C', name: 'Recurring COGS feed (Sheets/URL) configuration' },
  'SCR-030': { path: '/expenses/indirect', roles: ['finance'], domain: 'D', name: 'Indirect expenses' },
  'SCR-031': { path: '/expenses/variable', roles: ['finance'], domain: 'D', name: 'Variable / tag-based expenses' },
  'SCR-032': { path: '/settings/fees', roles: ['finance'], domain: 'D', name: 'Fee taxonomy & unknown fee codes' },
  'SCR-033': { path: '/settings/shipping-profiles', roles: ['finance'], domain: 'D', name: 'Shipping / pick-pack / payment-fee profiles' },
  'SCR-034': { path: '/reports/refunds', roles: ['finance'], domain: 'D', name: 'Refunds report' },
  'SCR-042': { path: '/automation/log', roles: ['admin', 'finance'], domain: 'E', name: 'Automation log (repricer writes; completed/pending)' },
  'SCR-047': { path: '/automation/approvals', roles: ['admin'], domain: 'E', name: 'Automation approval queue (repricer writes: maker-checker, canary, kill switch)' },
  'SCR-050': { path: '/customers/ltv', roles: ['owner', 'finance'], domain: 'F', name: 'LTV dashboard' },
  'SCR-051': { path: '/customers/cohorts', roles: ['owner', 'finance'], domain: 'F', name: 'Cohorts, retention, CAC, payback' },
  'SCR-052': { path: '/reports/repeat', roles: ['owner', 'finance'], domain: 'F', name: 'Repeat customers report' },
  'SCR-060': { path: '/inventory/planner', roles: ['ops'], domain: 'G', name: 'Inventory planner' },
  'SCR-061': { path: '/inventory/purchase-orders', roles: ['ops'], domain: 'G', name: 'Purchase orders' },
  'SCR-062': { path: '/inventory/suppliers', roles: ['ops'], domain: 'G', name: 'Suppliers' },
  'SCR-063': { path: '/inventory/shipments', roles: ['ops'], domain: 'G', name: 'FBA / inbound shipments' },
  'SCR-064': { path: '/inventory/history', roles: ['ops', 'finance'], domain: 'G', name: 'Stock history & reconciliation' },
  'SCR-065': { path: '/inventory/sourcing', roles: ['ops'], domain: 'G', name: 'Reseller / sourcing workflow (mobile scan)' },
  'SCR-070': { path: '/moneyback/lost-damaged', roles: ['ops', 'finance'], domain: 'H', name: 'Money Back — lost & damaged candidates' },
  'SCR-071': { path: '/moneyback/returns', roles: ['ops', 'finance'], domain: 'H', name: 'Money Back — returns not received / refund without return' },
  'SCR-072': { path: '/moneyback/fee-changes', roles: ['ops', 'finance'], domain: 'H', name: 'Money Back — fee changes (weight/dimension)' },
  'SCR-073': { path: '/moneyback/claims', roles: ['ops', 'finance'], domain: 'H', name: 'Claim tracker & realized credits' },
  'SCR-076': { path: '/alerts', roles: ['all'], domain: 'H', name: 'Alerts dashboard' },
  'SCR-077': { path: '/alerts/settings', roles: ['admin'], domain: 'H', name: 'Alert settings & routing' },
  'SCR-080': { path: '/pricing/repricer', roles: ['admin', 'finance'], domain: 'I', name: 'Repricer — strategy profiles & floors' },
  'SCR-081': { path: '/pricing/history', roles: ['finance'], domain: 'I', name: 'Repricer — price history & Buy Box observations' },
  'SCR-090': { path: '/channels/{channel}', roles: ['all'], domain: 'J', name: 'Walmart / eBay / TikTok Shop channel views (same dashboard layout, channel filter)' },
  'SCR-091': { path: '/channels/mcf', roles: ['finance'], domain: 'J', name: 'Multichannel fulfillment dedup review' },
  'SCR-138': { path: '/channels/uploads', roles: ['finance'], domain: 'J', name: 'Marketplace uploads: manual Amazon / Walmart CSV (orders, refunds, fees, settlements) with validate, duplicate check, undo and settlement reconciliation' },
  'SCR-100': { path: '/settings/connectors', roles: ['admin'], domain: 'K', name: 'Connectors & credentials' },
  'SCR-101': { path: '/settings/account', roles: ['admin', 'finance'], domain: 'K', name: 'Account settings: tax (GST/TCS/VAT), calculation logic, retention, other' },
  'SCR-110': { path: '/reports', roles: ['all'], domain: 'L', name: 'Reports catalogue & export' },
  'SCR-111': { path: '/reports/schedules', roles: ['admin'], domain: 'L', name: 'Scheduled reports & private destinations' },
  'SCR-112': { path: '/finance/cashflow', roles: ['finance'], domain: 'L', name: 'Cashflow' },
  'SCR-113': { path: '/finance/settlements', roles: ['finance'], domain: 'L', name: 'Accounting export / settlement bridge' },
  'SCR-114': { path: '/settings/diagnostics', roles: ['admin'], domain: 'L', name: 'Diagnostics, sync status, data lineage' },
  'SCR-115': { path: '/settings/users', roles: ['admin'], domain: 'A', name: 'Users, roles, access by function/product/market' },
  'SCR-116': { path: '/help', roles: ['all'], domain: 'L', name: 'Help / glossary / calculation tooltips' },
  'SCR-117': { path: '/m', roles: ['all'], domain: 'L', name: 'Mobile PWA shell & browser extension panel' },
  'SCR-118': { path: '/explain', roles: ['all'], domain: 'L', name: 'AI explain panel (optional)' },
  'SCR-120': { path: '/unified', roles: ['all'], domain: 'B', name: 'Unified dashboard (Amazon + Shopify + B2B) — tiles/chart/P&L/trends with channel & account filters' },
  'SCR-121': { path: '/unified/mix', roles: ['owner', 'finance'], domain: 'B', name: 'Channel & entity mix, consolidation and intercompany elimination' },
  'SCR-122': { path: '/b2b/customers', roles: ['finance', 'sales'], domain: 'M', name: 'B2B customer master (distributors, dealers, institutions, intercompany)' },
  'SCR-123': { path: '/b2b/invoices/new', roles: ['finance', 'sales'], domain: 'M', name: 'B2B invoice entry (manual, mobile-capable)' },
  'SCR-124': { path: '/b2b/invoices', roles: ['finance', 'sales'], domain: 'M', name: 'B2B invoices & credit notes list' },
  'SCR-125': { path: '/b2b/receivables', roles: ['finance'], domain: 'M', name: 'B2B receivables & collections (aging, TDS, MSME flag)' },
  'SCR-126': { path: '/b2b/import', roles: ['finance'], domain: 'M', name: 'B2B bulk import (CSV/XLSX) with validation & duplicate check' },
  'SCR-127': { path: '/b2b/territories', roles: ['owner', 'sales'], domain: 'M', name: 'Salesperson / territory performance' },
  'SCR-128': { path: '/settings/tax-masters', roles: ['admin', 'finance'], domain: 'M', name: 'Tax masters: HSN/GST rates, LUT, e-invoice & e-way bill settings' },
  'SCR-129': { path: '/explain/{metric}', roles: ['all'], domain: 'L', name: 'Calculation lineage drawer (\'How is this calculated?\')' },
  'SCR-130': { path: '(global)', roles: ['all'], domain: 'L', name: 'Data freshness & completeness bar' },
  'SCR-131': { path: '/targets', roles: ['owner', 'finance'], domain: 'B', name: 'Targets & budget vs actual' },
  'SCR-132': { path: '/customers/replenishment', roles: ['owner', 'sales'], domain: 'F', name: 'Replenishment due list (cartridge/candle repurchase cycles)' },
  'SCR-135': { path: '/settings/payment-fees', roles: ['finance'], domain: 'D', name: 'Payment fees per gateway' },
  'SCR-136': { path: '/settings/order-rules', roles: ['admin', 'finance'], domain: 'D', name: 'Order inclusion rules, COD/RTO cost settings' },
  'SCR-137': { path: '/inventory/products/{id}/settings', roles: ['ops'], domain: 'G', name: 'Product settings: velocity weights, seasonality, lead-time components' },
};

