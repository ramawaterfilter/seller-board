import {
  Blend, Boxes, ClipboardList, Clock, FileDown, FileText, LayoutDashboard, LayoutGrid, Package, PlugZap, Receipt,
  Settings, Store, Table2, Target, TriangleAlert, Truck, Upload, UserCog, UserRound, Users, Wallet,
  type LucideIcon,
} from 'lucide-react';
import { ROUTES, type ScreenId } from '../routes';
import { SCREEN_CONTRACTS } from '../screenContracts.generated';

/* Information architecture of the RAMA workbench mockup (docs/ux/mockup, replica M1).
   Only register screens appear; mockup screens awaiting CC-001 have no entry. */
export interface NavEntry { screen: ScreenId; label: string; icon: LucideIcon }
export interface NavGroupDef { label: string; items: NavEntry[] }

export const NAV_GROUPS: NavGroupDef[] = [
  { label: 'Shopify & B2B', items: [
    { screen: 'SCR-120', label: 'Business overview', icon: LayoutDashboard },
    { screen: 'SCR-003', label: 'Summary dashboard', icon: LayoutGrid },
    { screen: 'SCR-124', label: 'B2B invoices & credits', icon: FileText },
    { screen: 'SCR-122', label: 'B2B customers', icon: Users },
    { screen: 'SCR-125', label: 'Collections', icon: Clock },
    { screen: 'SCR-050', label: 'Customer economics', icon: UserRound },
  ] },
  { label: 'Profit & operations', items: [
    { screen: 'SCR-013', label: 'Profit & loss', icon: Table2 },
    { screen: 'SCR-121', label: 'Channel & entity mix', icon: Blend },
    { screen: 'SCR-131', label: 'Targets', icon: Target },
    { screen: 'SCR-020', label: 'Products & COGS', icon: Package },
    { screen: 'SCR-030', label: 'Expenses & fees', icon: Receipt },
    { screen: 'SCR-033', label: 'Shipping & fulfilment', icon: Truck },
    { screen: 'SCR-060', label: 'Inventory planner', icon: Boxes },
    { screen: 'SCR-061', label: 'Purchase orders', icon: ClipboardList },
    { screen: 'SCR-076', label: 'Exceptions', icon: TriangleAlert },
  ] },
  { label: 'Channels', items: [
    { screen: 'SCR-090', label: 'Marketplace channels', icon: Store },
    { screen: 'SCR-138', label: 'Marketplace uploads', icon: Upload },
  ] },
  { label: 'Reports & settings', items: [
    { screen: 'SCR-110', label: 'Reports & exports', icon: FileDown },
    { screen: 'SCR-112', label: 'Cashflow', icon: Wallet },
    { screen: 'SCR-100', label: 'Stores & data sources', icon: PlugZap },
    { screen: 'SCR-101', label: 'Account settings', icon: Settings },
    { screen: 'SCR-115', label: 'Users & access', icon: UserCog },
  ] },
];

/* Related-screen tab bars, as in the mockup. Screens that need a record id
   (e.g. SCR-137 product settings) or have no page (SCR-129 drawer, SCR-130 bar,
   SCR-117 mobile shell) are reached from their parent screen instead. */
export const TAB_GROUPS: ScreenId[][] = [
  ['SCR-120', 'SCR-012', 'SCR-013', 'SCR-014', 'SCR-015', 'SCR-017'],
  ['SCR-124', 'SCR-123', 'SCR-122', 'SCR-125', 'SCR-126', 'SCR-127', 'SCR-128'],
  ['SCR-050', 'SCR-051', 'SCR-052', 'SCR-132'],
  ['SCR-020', 'SCR-021', 'SCR-022', 'SCR-023', 'SCR-024', 'SCR-025'],
  ['SCR-030', 'SCR-031', 'SCR-032', 'SCR-033', 'SCR-034', 'SCR-135', 'SCR-136'],
  ['SCR-060', 'SCR-061', 'SCR-062', 'SCR-063', 'SCR-064', 'SCR-065'],
  ['SCR-076', 'SCR-070', 'SCR-071', 'SCR-072', 'SCR-073', 'SCR-077'],
  ['SCR-110', 'SCR-111', 'SCR-112', 'SCR-113', 'SCR-114', 'SCR-116', 'SCR-118'],
  ['SCR-100', 'SCR-101', 'SCR-115'],
];

const TAB_LABELS: Partial<Record<ScreenId, string>> = {
  'SCR-120': 'Overview', 'SCR-012': 'Chart', 'SCR-013': 'P&L', 'SCR-014': 'Regions',
  'SCR-015': 'Trends', 'SCR-017': 'Order items',
  'SCR-124': 'Invoices', 'SCR-123': 'New invoice', 'SCR-122': 'Customers',
  'SCR-125': 'Collections', 'SCR-126': 'Import', 'SCR-127': 'Sales performance',
  'SCR-128': 'Tax masters',
  'SCR-050': 'LTV overview', 'SCR-051': 'Cohorts', 'SCR-052': 'Repeat customers',
  'SCR-132': 'Replenishment due',
  'SCR-020': 'Products', 'SCR-021': 'COGS batches', 'SCR-022': 'Landed cost',
  'SCR-023': 'Import / export', 'SCR-024': 'Bundles', 'SCR-025': 'Recurring feeds',
  'SCR-030': 'Indirect expenses', 'SCR-031': 'Variable expenses', 'SCR-032': 'Fee mapping',
  'SCR-033': 'Shipping profiles', 'SCR-034': 'Refunds', 'SCR-135': 'Payment fees',
  'SCR-136': 'Order rules',
  'SCR-060': 'Inventory planner', 'SCR-061': 'Purchase orders', 'SCR-062': 'Suppliers',
  'SCR-063': 'Inbound', 'SCR-064': 'Stock history', 'SCR-065': 'Sourcing',
  'SCR-076': 'Alerts', 'SCR-070': 'Lost & damaged', 'SCR-071': 'Missing returns',
  'SCR-072': 'Fee changes', 'SCR-073': 'Claims', 'SCR-077': 'Alert routing',
  'SCR-110': 'Reports', 'SCR-111': 'Scheduled reports', 'SCR-112': 'Cashflow',
  'SCR-113': 'Accounting export', 'SCR-114': 'Diagnostics', 'SCR-116': 'Help',
  'SCR-118': 'AI explain panel',
  'SCR-100': 'Stores & data sources', 'SCR-101': 'Account settings', 'SCR-115': 'Users & access',
};

const NAV_LABELS = new Map(NAV_GROUPS.flatMap(g => g.items.map(i => [i.screen, i.label] as const)));

/** Short page title: nav label, else tab label, else the register name. */
export function screenTitle(screen: ScreenId): string {
  return NAV_LABELS.get(screen) ?? TAB_LABELS[screen] ?? ROUTES[screen].name;
}
export function tabLabel(screen: ScreenId): string {
  return TAB_LABELS[screen] ?? ROUTES[screen].name;
}
export function tabsFor(screen: ScreenId): ScreenId[] | undefined {
  return TAB_GROUPS.find(group => group.includes(screen));
}

/** Mockup module tag: register domain A..M -> M01..M13. */
/** Register IDs (module M02, release R1, SCR-xxx, Screen contract) are build-time only: shown in dev
    and test builds, dropped from `npm run build` so users never see internal numbering. */
export const SHOW_REGISTER_IDS: boolean = import.meta.env.DEV;

export function moduleTag(screen: ScreenId): string {
  return `M${String(ROUTES[screen].domain.charCodeAt(0) - 64).padStart(2, '0')}`;
}
export function releaseTag(screen: ScreenId): string {
  return SCREEN_CONTRACTS[screen].releases.join(' / ');
}

/** Reporting screens get the store / period / currency filter row. */
export function isReporting(screen: ScreenId): boolean {
  return ['B', 'F', 'J'].includes(ROUTES[screen].domain) || ['SCR-034', 'SCR-110', 'SCR-112', 'SCR-113'].includes(screen);
}

// Paths with a fragment are popovers inside their parent screen; '(global)' is not a page.
const ROUTABLE = (Object.keys(ROUTES) as ScreenId[])
  .filter(id => ROUTES[id].path.startsWith('/') && !ROUTES[id].path.includes('#'));
const PATTERNS = ROUTABLE.map(id => ({
  id,
  regex: new RegExp(`^${ROUTES[id].path.replace(/[.*+?^$()|[\]\\]/g, '\\$&')
    .replace(/\{[a-z_]+\}/g, '([^/]+)')}/?$`),
  keys: [...ROUTES[id].path.matchAll(/\{([a-z_]+)\}/g)].map(m => m[1]),
})).sort((a, b) => a.keys.length - b.keys.length); // fixed paths (/channels/mcf) beat /channels/{channel}
const ALIASES: Record<string, ScreenId> = { '/': 'SCR-120', '/dashboard': 'SCR-120' };

export interface RouteMatch { screen: ScreenId; params: Record<string, string> }

export function matchRoute(pathname: string): RouteMatch | null {
  if (ALIASES[pathname]) return { screen: ALIASES[pathname], params: {} };
  for (const pattern of PATTERNS) {
    const m = pattern.regex.exec(pathname);
    if (m) {
      try {
        return { screen: pattern.id, params: Object.fromEntries(
          pattern.keys.map((key, i) => [key, decodeURIComponent(m[i + 1])])) };
      } catch { return null; } // malformed %-escape (URIError): page not found
    }
  }
  return null;
}

/** Path for a screen; a missing parameter becomes 'all' (list view of that screen). */
export function pathFor(screen: ScreenId, params: Record<string, string> = {}): string {
  return ROUTES[screen].path.replace(/\{([a-z_]+)\}/g,
    (_, key: string) => encodeURIComponent(params[key] ?? 'all'));
}

/** Every routable screen (route coverage in tests). */
export const SEARCHABLE: ScreenId[] = ROUTABLE;
