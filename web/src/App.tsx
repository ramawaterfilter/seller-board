import { Component, lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType, type ReactNode } from 'react';
import { readPreference, writePreference } from './services/storage';
import { api, ApiError, send } from './services/http';
import { type Grant, type Identity } from './services/auth';
import { ThemeToggle as ThemeButton } from './components/molecules/ThemeToggle';
import { EmptyState } from './components/templates';
import { DataQualityBar } from './components/organisms/DataQualityBar';
import { LineageContext } from './components/organisms/LineageDrawer';
import { Notice, Tabs } from './components/molecules';
import { ReportFilters, ScreenContractDrawer, Sidebar, TopBar } from './components/organisms';
import { AppShell, AuthLayout, ErrorState } from './components/templates';
import { FilterContext } from './hooks/useReportFilter';
import { DirectoryContext, useWorkspaceDirectory } from './hooks/useWorkspaceDirectory';
import { ROUTES, type ScreenId } from './routes';
import { SCREEN_CONTRACTS } from './screenContracts.generated';
import { Login } from './pages/auth/Login';
import { WorkspacePicker } from './pages/auth/WorkspacePicker';
import { Stub } from './pages/Stub';
import { feedbackHref } from './utils/feedback';
import { filterQuery, parseFilter, type ReportFilter } from './utils/reportFilter';
import { isReporting, matchRoute, moduleTag, pathFor, releaseTag, screenTitle, SHOW_REGISTER_IDS, tabLabel, tabsFor } from './config/nav';

/* Per-route code splitting: each screen is its own chunk, fetched on first visit (Suspense
   fallback below). Login, the workspace picker and the tiny route stub stay eager (entry screens). */
/** A screen that fails to load or render shows an error with a reload, not a blank app. */
class ScreenBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <ErrorState message="This screen could not be loaded." retry={() => window.location.reload()} />
      : this.props.children;
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- lazy() accepts any screen's props
function lazyPage<K extends string, M extends Record<K, ComponentType<any>>>(load: () => Promise<M>, name: K) {
  return lazy(() => load().then(m => ({ default: m[name] })));
}
const Overview = lazyPage(() => import('./pages/profit/Overview'), 'Overview');
const PnL = lazyPage(() => import('./pages/profit/PnL'), 'PnL');
const Chart = lazyPage(() => import('./pages/profit/Chart'), 'Chart');
const AlertRouting = lazyPage(() => import('./pages/exceptions/AlertRouting'), 'AlertRouting');
const Alerts = lazyPage(() => import('./pages/exceptions/Alerts'), 'Alerts');
const Claims = lazyPage(() => import('./pages/exceptions/Claims'), 'Claims');
const MoneyBack = lazyPage(() => import('./pages/exceptions/MoneyBack'), 'MoneyBack');
const AccountingExport = lazyPage(() => import('./pages/reports/AccountingExport'), 'AccountingExport');
const Cashflow = lazyPage(() => import('./pages/reports/Cashflow'), 'Cashflow');
const ReportsCatalogue = lazyPage(() => import('./pages/reports/ReportsCatalogue'), 'ReportsCatalogue');
const Schedules = lazyPage(() => import('./pages/reports/Schedules'), 'Schedules');
const Bundles = lazyPage(() => import('./pages/costs/Bundles'), 'Bundles');
const CostImport = lazyPage(() => import('./pages/costs/CostImport'), 'CostImport');
const CourierActuals = lazyPage(() => import('./pages/costs/Courier'), 'CourierActuals');
const LandedCost = lazyPage(() => import('./pages/costs/LandedCost'), 'LandedCost');
const RefundsReport = lazyPage(() => import('./pages/costs/RefundsReport'), 'RefundsReport');
const B2BCustomers = lazyPage(() => import('./pages/b2b/B2BCustomers'), 'Customers');
const InvoiceEntry = lazyPage(() => import('./pages/b2b/InvoiceEntry'), 'InvoiceEntry');
const Invoices = lazyPage(() => import('./pages/b2b/Invoices'), 'Invoices');
const B2BImport = lazyPage(() => import('./pages/b2b/B2BImport'), 'B2BImport');
const TaxMasters = lazyPage(() => import('./pages/b2b/TaxMasters'), 'TaxMasters');
const Collections = lazyPage(() => import('./pages/b2b/CollectionsList'), 'Collections');
const Performance = lazyPage(() => import('./pages/b2b/Performance'), 'Performance');
const Inbound = lazyPage(() => import('./pages/inventory/Inbound'), 'Inbound');
const InventoryPlanner = lazyPage(() => import('./pages/inventory/InventoryPlanner'), 'InventoryPlanner');
const ProductSettings = lazyPage(() => import('./pages/inventory/ProductSettings'), 'ProductSettings');
const PurchaseOrders = lazyPage(() => import('./pages/inventory/PurchaseOrders'), 'PurchaseOrders');
const StockHistory = lazyPage(() => import('./pages/inventory/StockHistory'), 'StockHistory');
const StockFeeds = lazyPage(() => import('./pages/inventory/StockFeeds'), 'StockFeeds');
const Warehouses = lazyPage(() => import('./pages/inventory/Warehouses'), 'Warehouses');
const Suppliers = lazyPage(() => import('./pages/inventory/Suppliers'), 'Suppliers');
const Cohorts = lazyPage(() => import('./pages/customers/Cohorts'), 'Cohorts');
const LtvOverview = lazyPage(() => import('./pages/customers/LtvOverview'), 'LtvOverview');
const RepeatCustomers = lazyPage(() => import('./pages/customers/RepeatCustomers'), 'RepeatCustomers');
const ReplenishmentDue = lazyPage(() => import('./pages/customers/ReplenishmentDue'), 'ReplenishmentDue');
const OrderItems = lazyPage(() => import('./pages/profit/OrderItems'), 'OrderItems');
const Regions = lazyPage(() => import('./pages/profit/Regions'), 'Regions');
const Trends = lazyPage(() => import('./pages/profit/Trends'), 'Trends');
const Mix = lazyPage(() => import('./pages/profit/Mix'), 'Mix');
const Targets = lazyPage(() => import('./pages/profit/Targets'), 'Targets');
const Products = lazyPage(() => import('./pages/costs/Products'), 'Products');
const CogsBatches = lazyPage(() => import('./pages/costs/CogsBatches'), 'CogsBatches');
const FeeMapping = lazyPage(() => import('./pages/costs/FeeMapping'), 'FeeMapping');
const Expenses = lazyPage(() => import('./pages/costs/Expenses'), 'Expenses');
const AdSpend = lazyPage(() => import('./pages/costs/AdSpend'), 'AdSpend');
const OrderRules = lazyPage(() => import('./pages/costs/OrderRules'), 'OrderRules');
const PaymentFees = lazyPage(() => import('./pages/costs/PaymentFees'), 'PaymentFees');
const ShippingProfiles = lazyPage(() => import('./pages/costs/ShippingProfiles'), 'ShippingProfiles');
const Channels = lazyPage(() => import('./pages/channels/Channels'), 'Channels');
const MarketplaceUploads = lazyPage(() => import('./pages/channels/MarketplaceUploads'), 'MarketplaceUploads');
const Users = lazyPage(() => import('./pages/settings/Users'), 'Users');
const AccountSettings = lazyPage(() => import('./pages/settings/AccountSettings'), 'AccountSettings');
const MyAccess = lazyPage(() => import('./pages/settings/MyAccess'), 'MyAccess');
const Diagnostics = lazyPage(() => import('./pages/settings/Diagnostics'), 'Diagnostics');
const Help = lazyPage(() => import('./pages/settings/Help'), 'Help');
const SummaryDashboard = lazyPage(() => import('./pages/profit/Summary'), 'SummaryDashboard');

const HOME = pathFor('SCR-120');
const currentLocation = () => ({ path: window.location.pathname, search: window.location.search });

const STOCK_TABS = [{ id: 'history', label: 'Stock history' }, { id: 'locations', label: 'Warehouses & locations' },
  { id: 'feeds', label: 'Stock feeds' }] as const;
const EXPENSE_TABS = [{ id: 'expenses', label: 'Indirect expenses' }, { id: 'ad-spend', label: 'Manual ad spend' }] as const;

const WORKSPACE_KEY = 'rci-workspace'; // a workspace id (preference, not PII)

export function App() {
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState(false);
  const [location, setLocation] = useState(currentLocation);
  const [workspace, setWorkspace] = useState('');
  const [grants, setGrants] = useState<Grant[] | null>(null);
  const [grantError, setGrantError] = useState('');
  const [grantAttempt, setGrantAttempt] = useState(0);
  const [signingOut, setSigningOut] = useState(false);
  const [theme, setTheme] = useState(() => {
    return readPreference('rci-theme') === 'light' ? 'light' : 'dark';
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    writePreference('rci-theme', theme);
  }, [theme]);
  useEffect(() => {
    const changed = () => setLocation(currentLocation());
    window.addEventListener('popstate', changed);
    return () => window.removeEventListener('popstate', changed);
  }, []);
  const navigate = useCallback((next: string, replace = false) => {
    window.history[replace ? 'replaceState' : 'pushState'](null, '', next);
    setLocation(currentLocation());
  }, []);

  const filter = useMemo(() => parseFilter(location.search), [location.search]);
  const setFilter = useCallback((next: Partial<ReportFilter>) => {
    navigate(location.path + filterQuery({ ...filter, ...next }), true);
  }, [navigate, location.path, filter]);
  const go = useCallback((screen: ScreenId) => navigate(pathFor(screen) + filterQuery(filter)),
    [navigate, filter]);

  async function restoreSession(signal?: AbortSignal) {
    setLoading(true); setError('');
    try {
      const me = await api<Identity>('/me', { signal });
      setIdentity(me);
      // a reload keeps the workspace last picked in this browser, if the user still belongs to it
      const last = readPreference(WORKSPACE_KEY);
      if (last && me.workspace_ids.includes(last)) setWorkspace(last);
    }
    catch (err) {
      if (signal?.aborted) return;
      setIdentity(null);
      if (!(err instanceof ApiError && err.status === 401)) setError(err instanceof Error ? err.message : 'Unable to load your session.');
    } finally { if (!signal?.aborted) setLoading(false); }
  }
  useEffect(() => {
    const controller = new AbortController();
    void restoreSession(controller.signal);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    setGrants(null); setGrantError('');
    if (!identity || !workspace || preview) return;
    const controller = new AbortController();
    api<{ grants: Grant[] }>('/auth/permissions', {
      headers: { 'X-Workspace-Id': workspace }, signal: controller.signal,
    }).then(result => setGrants(result.grants)).catch(err => {
      if (controller.signal.aborted) return;
      if (err instanceof ApiError && err.status === 401) { setIdentity(null); setWorkspace(''); }
      else setGrantError(err instanceof Error ? err.message : 'Unable to load permissions.');
    });
    return () => controller.abort();
  }, [identity, workspace, preview, grantAttempt]);

  async function authenticated() {
    setIdentity(await api<Identity>('/me'));
    setWorkspace(''); setPreview(false); navigate('/workspaces');
  }
  async function logout() {
    if (preview) { setPreview(false); navigate('/auth/login'); return; }
    if (!identity || signingOut) return;
    setSigningOut(true); setError('');
    try {
      await api('/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': identity.csrf_token } });
      setIdentity(null); setWorkspace(''); navigate('/auth/login');
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { setIdentity(null); setWorkspace(''); }
      else setError(err instanceof Error ? err.message : 'Sign out failed. Please try again.');
    } finally { setSigningOut(false); }
  }
  const expireSession = useCallback(() => {
    setIdentity(null); setWorkspace('');
    window.history.replaceState(null, '', '/auth/login'); setLocation(currentLocation());
  }, []);
  const shellWorkspace = identity && !preview ? workspace : '';
  const directory = useWorkspaceDirectory(shellWorkspace, preview, expireSession);
  const filterValue = useMemo(() => ({ filter, setFilter }), [filter, setFilter]);
  const lineage = useMemo(() => ({ workspace, preview, onSessionExpired: expireSession, go }),
    [workspace, preview, expireSession, go]);
  const toggleTheme = () => setTheme(theme === 'dark' ? 'light' : 'dark');
  const themeButton = <ThemeButton theme={theme} toggle={toggleTheme} />;

  if (loading) return <AuthLayout busy><Notice>Loading your workspace…</Notice></AuthLayout>;
  if (!identity && !preview) return <Login onAuthenticated={authenticated}
    preview={() => { setPreview(true); setError(''); navigate(HOME); }} theme={theme} toggleTheme={toggleTheme}
    notice={error && <ErrorState message={error} retry={() => void restoreSession()} />} />;

  if (!preview && (!workspace || location.path === '/workspaces')) return <WorkspacePicker identity={identity}
    error={error} theme={themeButton} onLogout={() => void logout()} signingOut={signingOut}
    onPick={id => { setWorkspace(id); writePreference(WORKSPACE_KEY, id); navigate(location.path === '/workspaces' || location.path.startsWith('/auth') ? HOME : location.path + location.search); }} />;

  const match = matchRoute(location.path);
  const screen = match?.screen ?? null;
  const workspaceName = identity?.workspaces?.find(w => w.id === workspace)?.name
    ?? `Workspace ${(identity?.workspace_ids.indexOf(workspace) ?? 0) + 1}`;
  const canManageUsers = preview || (grants?.some(g => ['*', 'users.manage'].includes(g.function_code) && g.product_scope === '*') ?? false);
  const canReadProfit = preview || grants?.some(g => g.function_code === 'profit.read');
  const common = { workspace, csrf: identity?.csrf_token ?? '', grants: grants ?? [], preview, onSessionExpired: expireSession };
  const demo = identity?.workspaces?.find(w => w.id === workspace)?.demo_mode ?? false;
  const has = (...codes: string[]) => preview || (grants ?? []).some(g => ['*', ...codes].includes(g.function_code) && g.product_scope === '*');
  const openBatches = (id: string) => navigate(pathFor('SCR-021', { id }) + filterQuery(filter));
  const openSettings = (id: string) => navigate(pathFor('SCR-137', { id }) + filterQuery(filter));

  function page() {
    if (location.path === '/settings') return <MyAccess identity={identity} workspace={workspace} grants={grants ?? []}
      preview={preview} canManageUsers={canManageUsers} onNavigate={path => navigate(path)} />;
    if (!screen) return <EmptyState title="Page not found" detail="This address is not a screen of the workbench. Use the navigation." />;
    switch (screen) {
      case 'SCR-120':
      case 'SCR-010':
      case 'SCR-013':
      case 'SCR-012':
      case 'SCR-014':
      case 'SCR-015':
      case 'SCR-017':
      case 'SCR-090': {
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Your workspace does not include profit.read permission. Ask your administrator for access." />;
        const profit = { workspace, preview, onSessionExpired: expireSession };
        if (screen === 'SCR-013') return <PnL key={workspace} {...profit} />;
        if (screen === 'SCR-012') return <Chart key={workspace} {...profit} />;
        if (screen === 'SCR-014') return <Regions key={workspace} {...profit} />;
        if (screen === 'SCR-015') return <Trends key={workspace} {...profit} />;
        if (screen === 'SCR-017') return <OrderItems key={workspace} {...profit} />;
        return <Overview key={workspace} {...profit} lockedChannel={screen === 'SCR-090' ? match?.params.channel : undefined} />;
      }
      case 'SCR-138':
        if (!has('costing.read', 'costing.write')) return <EmptyState title="Costing access not assigned" detail="Marketplace uploads need the costing.read permission. Ask your administrator for access." />;
        return <MarketplaceUploads key={workspace} workspace={workspace} preview={preview} onSessionExpired={expireSession} csrf={common.csrf}
          canWrite={!preview && !demo && has('costing.write')} isAdmin={!preview && !demo && has('users.manage')} />;
      case 'SCR-003':
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Your workspace does not include profit.read permission. Ask your administrator for access." />;
        return <SummaryDashboard key={workspace} workspace={workspace} preview={preview} onSessionExpired={expireSession}
          onOpenStore={id => navigate(pathFor('SCR-120') + filterQuery({ ...filter, store: id }))} />;
      case 'SCR-121':
      case 'SCR-131':
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Your workspace does not include profit.read permission. Ask your administrator for access." />;
        if (screen === 'SCR-131') return <Targets key={workspace} workspace={workspace} preview={preview}
          onSessionExpired={expireSession} csrf={common.csrf} readOnly={preview || demo || !has('costing.write')} />;
        return <Mix key={workspace} workspace={workspace} preview={preview} onSessionExpired={expireSession}
          onOpenCell={(entity, channel) => navigate(pathFor('SCR-120') + filterQuery({ ...filter, entity, channel, store: '' }))}
          onOpenInvoice={id => navigate(`${pathFor('SCR-124')}?invoice=${encodeURIComponent(id)}`)} />;
      case 'SCR-020':
      case 'SCR-021':
      case 'SCR-030':
      case 'SCR-031':
      case 'SCR-032':
      case 'SCR-033':
      case 'SCR-135':
      case 'SCR-136':
      case 'SCR-022':
      case 'SCR-023':
      case 'SCR-024':
      case 'SCR-025':
      case 'SCR-034': {
        if (!has('costing.read', 'costing.write')) return <EmptyState title="Costing access not assigned" detail="Your workspace does not include costing.read permission. Ask your administrator for access." />;
        const costs = { workspace, csrf: common.csrf, preview, onSessionExpired: expireSession,
          readOnly: preview || demo || !has('costing.write') };
        if (screen === 'SCR-020') return <Products key={workspace} {...costs} onOpenBatches={openBatches} />;
        if (screen === 'SCR-021') return <CogsBatches key={`${workspace}:${match?.params.id}`} {...costs}
          variantId={match?.params.id ?? 'all'} onOpenBatches={openBatches} />;
        if (screen === 'SCR-030') {
          // WP-37 manual ad spend: no register screen id fits it (routes.ts is generated), so it is a tab of SCR-030.
          const tab = EXPENSE_TABS.find(t => t.id === new URLSearchParams(location.search).get('tab'))?.id ?? 'expenses';
          return <div className="flex flex-col gap-4">
            <Tabs label="Expense views" tabs={EXPENSE_TABS} active={tab}
              onSelect={id => navigate(pathFor('SCR-030') + (id === 'expenses' ? '' : `?tab=${id}`))} />
            {tab === 'expenses' && <Expenses key={`${workspace}:${screen}`} {...costs} kind="indirect" />}
            {tab === 'ad-spend' && <AdSpend key={workspace} {...costs} />}</div>;
        }
        if (screen === 'SCR-031') return <Expenses key={`${workspace}:${screen}`} {...costs} kind="variable" />;
        if (screen === 'SCR-033') return <ShippingProfiles key={workspace} {...costs}
          renderCourier={stores => <CourierActuals {...costs} stores={stores} />} />; // CON-32 actuals block
        if (screen === 'SCR-135') return <PaymentFees key={workspace} {...costs} />;
        if (screen === 'SCR-136') return <OrderRules key={workspace} {...costs} />;
        if (screen === 'SCR-022') return <LandedCost key={workspace} {...costs} />;
        if (screen === 'SCR-023' || screen === 'SCR-025') return <CostImport key={workspace} {...costs} />;
        if (screen === 'SCR-024') return <Bundles key={workspace} {...costs} />;
        if (screen === 'SCR-034') return <RefundsReport key={workspace} {...costs} />;
        return <FeeMapping key={workspace} {...costs} />;
      }
      case 'SCR-050':
      case 'SCR-051':
      case 'SCR-052':
      case 'SCR-132': {
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Customer economics need profit.read permission. Ask your administrator for access." />;
        const cust = { workspace, preview, onSessionExpired: expireSession };
        if (screen === 'SCR-051') return <Cohorts key={workspace} {...cust} />;
        if (screen === 'SCR-052') return <RepeatCustomers key={workspace} {...cust} />;
        if (screen === 'SCR-132') return <ReplenishmentDue key={workspace} {...cust} csrf={common.csrf}
          readOnly={preview || demo || !has('costing.write')} />;
        return <LtvOverview key={workspace} {...cust} />;
      }
      case 'SCR-060':
      case 'SCR-061':
      case 'SCR-062':
      case 'SCR-063':
      case 'SCR-064':
      case 'SCR-137': {
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Inventory needs profit.read permission. Ask your administrator for access." />;
        const inv = { workspace, preview, onSessionExpired: expireSession };
        const write = { ...inv, csrf: common.csrf, readOnly: preview || demo || !has('inventory.write') };
        if (screen === 'SCR-061') return <PurchaseOrders key={workspace} {...write} />;
        if (screen === 'SCR-062') return <Suppliers key={workspace} {...write} />;
        if (screen === 'SCR-063') return <Inbound key={workspace} {...inv} />;
        if (screen === 'SCR-064') {
          // WP-15: no register screen id fits these (routes.ts is generated), so they are tabs of SCR-064.
          const tab = STOCK_TABS.find(t => t.id === new URLSearchParams(location.search).get('tab'))?.id ?? 'history';
          return <div className="flex flex-col gap-4">
            <Tabs label="Stock views" tabs={STOCK_TABS} active={tab}
              onSelect={id => navigate(pathFor('SCR-064') + (id === 'history' ? filterQuery(filter) : `?tab=${id}`))} />
            {tab === 'history' && <StockHistory key={workspace} {...inv} />}
            {tab === 'locations' && <Warehouses key={workspace} {...write} />}
            {tab === 'feeds' && <StockFeeds key={workspace} {...write} />}</div>;
        }
        if (screen === 'SCR-137') return <ProductSettings key={`${workspace}:${match?.params.id}`} {...write}
          variantId={match?.params.id ?? ''} />;
        return <InventoryPlanner key={workspace} {...inv} onOpenSettings={openSettings} />;
      }
      case 'SCR-076':
      case 'SCR-077':
      case 'SCR-070':
      case 'SCR-071':
      case 'SCR-072':
      case 'SCR-073': {
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Exceptions need profit.read permission. Ask your administrator for access." />;
        const base = { workspace, preview, onSessionExpired: expireSession, csrf: common.csrf };
        const alertsRO = preview || demo || !has('alerts.manage');
        const mbRO = preview || demo || !has('moneyback.write');
        if (screen === 'SCR-076') return <Alerts key={workspace} {...base} readOnly={alertsRO} />;
        if (screen === 'SCR-077') return <AlertRouting key={workspace} {...base} readOnly={alertsRO} />;
        if (screen === 'SCR-073') return <Claims key={workspace} {...base} readOnly={mbRO} />;
        const group = screen === 'SCR-070' ? 'lost-damaged' : screen === 'SCR-071' ? 'returns' : 'fee-changes';
        return <MoneyBack key={`${workspace}:${screen}`} {...base} readOnly={mbRO} group={group} />;
      }
      case 'SCR-122':
      case 'SCR-123':
      case 'SCR-124':
      case 'SCR-125':
      case 'SCR-126':
      case 'SCR-127':
      case 'SCR-128': {
        if (!has('b2b.read')) return <EmptyState title="B2B access not assigned" detail="B2B screens need the b2b.read permission. Ask your administrator for access." />;
        const b2b = { workspace, preview, onSessionExpired: expireSession, csrf: common.csrf,
          canWrite: !preview && !demo && has('b2b.write'), canApprove: !preview && !demo && has('b2b.approve') };
        if (screen === 'SCR-122') return <B2BCustomers key={workspace} {...b2b} />;
        if (screen === 'SCR-123') return <InvoiceEntry key={workspace} {...b2b} onSaved={() => go('SCR-124')} />;
        if (screen === 'SCR-126') return <B2BImport key={workspace} {...b2b} />;
        if (screen === 'SCR-125') return <Collections key={workspace} {...b2b} />;
        if (screen === 'SCR-127') return <Performance key={workspace} {...b2b} />;
        if (screen === 'SCR-128') return <TaxMasters key={workspace} {...b2b}
          canTaxWrite={!preview && !demo && has('tax.master.write')} canTaxApprove={!preview && !demo && has('tax.master.approve')} />;
        return <Invoices key={workspace} {...b2b} focus={new URLSearchParams(location.search).get('invoice') ?? undefined} />;
      }
      case 'SCR-110':
      case 'SCR-111':
      case 'SCR-112':
      case 'SCR-113': {
        if (!canReadProfit) return <EmptyState title="Profit access not assigned" detail="Reports need profit.read permission. Ask your administrator for access." />;
        const base = { workspace, preview, onSessionExpired: expireSession, csrf: common.csrf };
        const reportsRO = preview || demo || !has('reports.schedule');
        const financeRO = preview || demo || !has('costing.write');
        if (screen === 'SCR-111') return <Schedules key={workspace} {...base} readOnly={reportsRO} />;
        if (screen === 'SCR-112') return <Cashflow key={workspace} {...base} readOnly={financeRO} />;
        if (screen === 'SCR-113') return <AccountingExport key={workspace} {...base} readOnly={financeRO} />;
        return <ReportsCatalogue key={workspace} {...base} readOnly={reportsRO} />;
      }
      case 'SCR-100': return <Channels key={workspace} {...common} />;
      case 'SCR-101': return <AccountSettings key={workspace} {...common} />;
      case 'SCR-115': return <Users key={workspace} {...common} />;
      case 'SCR-114': return <Diagnostics key={workspace} {...common} />;
      case 'SCR-116': return <Help key={workspace} {...common} />;
      default: return <Stub screenId={screen} />;
    }
  }

  const tabs = screen ? tabsFor(screen) : undefined;
  const meta = screen ? SCREEN_CONTRACTS[screen] : undefined;
  return <FilterContext.Provider value={filterValue}><LineageContext.Provider value={lineage}>
    <DirectoryContext.Provider value={directory}>
    <AppShell
      sidebar={<Sidebar screen={screen} workspaceName={workspaceName} preview={preview} go={go} />}
      topBar={<TopBar directory={directory} workspaceName={workspaceName} preview={preview} theme={themeButton}
        onSwitchWorkspace={() => navigate('/workspaces')} onMyAccess={() => navigate('/settings')}
        onLogout={() => void logout()} signingOut={signingOut} feedbackHref={feedbackHref(screen, location.path)} />}
      banner={preview ? 'Interface preview · No account access or business data' : undefined}
      heading={screen ? { module: SHOW_REGISTER_IDS ? moduleTag(screen) : undefined, title: screenTitle(screen),
        description: ROUTES[screen].name,
        release: SHOW_REGISTER_IDS && meta?.releases.length ? releaseTag(screen) : undefined } : undefined}
      actions={screen && SHOW_REGISTER_IDS && <ScreenContractDrawer screen={screen} />}
      tabs={screen && tabs && <Tabs label="Related screens" tabs={tabs.map(id => ({ id, label: tabLabel(id) }))}
        active={screen} onSelect={go} />}
      filters={screen && isReporting(screen) && <ReportFilters directory={directory} />}
      quality={screen && <DataQualityBar workspace={workspace} preview={preview} onSessionExpired={expireSession} go={go}
        note="Sign in to a workspace to see source freshness; each figure shows its own flags"
        {...(!preview && !demo && has('costing.write') && {
          renderCogsUpload: (done: () => void) => <CostImport workspace={workspace} csrf={common.csrf} preview={false}
            readOnly={false} onSessionExpired={expireSession} compact onApplied={done} />,
          renderCourierUpload: (stores: { id: string; name: string }[], done: () => void) => <CourierActuals
            workspace={workspace} csrf={common.csrf} preview={false} readOnly={false} onSessionExpired={expireSession}
            stores={stores} onImported={done} />,
          mapSku: (storeId: string, channelSku: string, variantId: string) => send('POST', '/products/sku-map',
            workspace, common.csrf, { store_id: storeId, channel_sku: channelSku, variant_id: variantId }),
        })} />}
      footnote="Missing data is never shown as zero"
      >
      {error && <ErrorState message={error} />}
      {!preview && grantError ? <ErrorState message={grantError} retry={() => setGrantAttempt(grantAttempt + 1)} />
        : !preview && !grants ? <Notice>Loading workspace permissions…</Notice>
          : <ScreenBoundary key={location.path}>
            <Suspense fallback={<Notice>Loading screen…</Notice>}>{page()}</Suspense></ScreenBoundary>}
    </AppShell>
  </DirectoryContext.Provider></LineageContext.Provider></FilterContext.Provider>;
}
