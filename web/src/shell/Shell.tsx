import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Building2, ChevronRight, FileSearch, LayoutGrid, LogOut, Search, ShieldCheck, UserRound } from 'lucide-react';
import { api, ApiError } from '../services/http';
import { Brand, Dialog } from '../components/ui';
import { DataQualityBar } from '../components/DataQualityBar';
import { LineageContext } from '../components/LineageDrawer';
import { ROUTES, type ScreenId } from '../routes';
import { SCREEN_CONTRACTS } from '../screenContracts.generated';
import { CommandPalette } from './CommandPalette';
import { FilterContext } from '../hooks/useReportFilter';
import { PERIODS, type ReportFilter } from '../utils/reportFilter';
import { isReporting, moduleTag, NAV_GROUPS, pathFor, releaseTag, screenTitle, tabLabel, tabsFor } from '../config/nav';

interface Store { id: string; name: string; channel: string; market: string; currency: string; active: boolean; legal_entity_id: string | null }
interface Entity { id: string; name: string; country?: string; active: boolean }
interface Directory { reportingCurrency: string; demo: boolean; stores: Store[]; entities: Entity[] }

const CHANNEL_LABELS: Record<string, string> = {
  amazon: 'Amazon', shopify: 'Shopify', b2b: 'B2B', walmart: 'Walmart', ebay: 'eBay',
  tiktok_shop: 'TikTok Shop', other: 'Other',
};
const EMPTY: Directory = { reportingCurrency: '', demo: false, stores: [], entities: [] };
const NAV_SCREENS = new Set(NAV_GROUPS.flatMap(g => g.items.map(i => i.screen)));

export function Shell({ screen, filter, setFilter, go, workspace, workspaceName, preview, theme,
  onSwitchWorkspace, onMyAccess, onLogout, signingOut, onSessionExpired, children }: {
  screen: ScreenId | null; filter: ReportFilter; setFilter: (next: Partial<ReportFilter>) => void;
  go: (screen: ScreenId) => void; workspace: string; workspaceName: string; preview: boolean;
  theme: ReactNode; onSwitchWorkspace: () => void; onMyAccess: () => void; onLogout: () => void; signingOut: boolean;
  onSessionExpired: () => void; children: ReactNode;
}) {
  const [directory, setDirectory] = useState<Directory>(EMPTY);
  const [searching, setSearching] = useState(false);
  const [contract, setContract] = useState(false);

  useEffect(() => {
    setDirectory(EMPTY);
    if (preview || !workspace) return;
    const controller = new AbortController();
    const get = <T,>(path: string) => api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal });
    Promise.all([
      get<{ reporting_currency: string; demo_mode: boolean }>('/workspace/settings'),
      get<{ stores: Store[] }>('/stores'),
      get<{ legal_entities: Entity[] }>('/legal-entities'),
    ]).then(([settings, stores, entities]) => setDirectory({
      reportingCurrency: settings.reporting_currency, demo: settings.demo_mode,
      stores: stores.stores.filter(s => s.active), entities: entities.legal_entities.filter(e => e.active),
    })).catch(err => {
      // Filters fall back to "all"; the page itself reports its own load errors.
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
    });
    return () => controller.abort();
  }, [workspace, preview, onSessionExpired]);

  useEffect(() => {
    const open = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault(); setSearching(true);
      }
    };
    window.addEventListener('keydown', open);
    return () => window.removeEventListener('keydown', open);
  }, []);

  const entityStores = directory.stores.filter(s => filter.entity === 'consolidated' || s.legal_entity_id === filter.entity);
  const channels = [...new Set([...entityStores.map(s => s.channel), 'b2b'])];
  const stores = entityStores.filter(s => !filter.channel || s.channel === filter.channel);
  const currencies = [...new Set([directory.reportingCurrency, ...stores.map(s => s.currency)].filter(Boolean))];
  const filterValue = useMemo(() => ({ filter, setFilter }), [filter, setFilter]);
  const lineage = useMemo(() => ({ workspace, preview, onSessionExpired, go }), [workspace, preview, onSessionExpired, go]);
  const tabs = screen ? tabsFor(screen) : undefined;
  const meta = screen ? SCREEN_CONTRACTS[screen] : undefined;

  return <FilterContext.Provider value={filterValue}><LineageContext.Provider value={lineage}>
    <div className="app-shell"><a className="skip-link" href="#main">Skip to content</a>
      <aside className="sidebar"><Brand />
        <div className="workspace-badge"><span className="workspace-initials" aria-hidden="true">
          {(workspaceName || 'RCI').split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase()}</span>
          <span><strong>{preview ? 'Interface preview' : workspaceName}</strong><small>Commerce workbench</small></span></div>
        <nav aria-label="Main navigation" className="side-nav">
          {NAV_GROUPS.map(group => <div key={group.label} className="nav-section">
            <span className="nav-caption">{group.label}</span>
            {group.items.map(({ screen: id, label, icon: Icon }) => {
              // A tab screen without its own nav entry highlights its group's first screen.
              const active = screen === id || (tabs?.[0] === id && !NAV_SCREENS.has(screen as ScreenId));
              return <button key={id} type="button" className={`nav-item${active ? ' active' : ''}`}
                aria-current={active ? 'page' : undefined} onClick={() => go(id)}>
                <Icon size={17} aria-hidden="true" /><span className="nav-label">{label}</span>
                <span className="mini-id">{moduleTag(id)}</span></button>;
            })}
          </div>)}
        </nav>
        <div className="sidebar-bottom">
          <button type="button" className="secondary-button all-screens" onClick={() => setSearching(true)}>
            <LayoutGrid size={16} aria-hidden="true" />All screens</button>
          <p className="tiny">Shopify + B2B focus</p></div>
      </aside>
      <div className="app-body">
        <header className="topbar">
          <div className="topbar-filters">
            <label className="topbar-field"><span>Entity</span>
              <select value={filter.entity} onChange={e => setFilter({ entity: e.target.value, store: '' })}>
                <option value="consolidated">Consolidated</option>
                {directory.entities.map(e => <option key={e.id} value={e.id}>{e.name}{e.country ? ` · ${e.country}` : ''}</option>)}
              </select></label>
            <label className="topbar-field"><span>Reporting data</span>
              <select value={filter.channel} onChange={e => setFilter({ channel: e.target.value, store: '' })}>
                <option value="">All</option>
                {channels.map(c => <option key={c} value={c}>{CHANNEL_LABELS[c] ?? c}</option>)}
              </select></label>
          </div>
          <div className="inline-actions">
            <button type="button" className="search-trigger" onClick={() => setSearching(true)}>
              <Search size={15} aria-hidden="true" /><span>Search screens</span><kbd>Ctrl K</kbd></button>
            <span className="status-pill"><span className="status-dot" aria-hidden="true" />
              {preview ? 'Preview' : directory.demo ? 'Demo · read only' : 'Local data'}</span>
            {!preview && <button type="button" className="workspace-switch" onClick={onSwitchWorkspace}>
              <Building2 size={16} aria-hidden="true" /><span>{workspaceName}</span></button>}
            {theme}
            <button type="button" className="icon-button" onClick={onMyAccess} aria-label="My access">
              <UserRound size={18} /></button>
            <button type="button" className="icon-button" onClick={onLogout} disabled={signingOut}
              aria-label={preview ? 'Exit preview' : 'Sign out'}><LogOut size={18} /></button>
          </div>
        </header>
        <main className="main-content" id="main">
          {preview && <div className="release-banner"><ShieldCheck size={17} />
            <span>Interface preview · No account access or business data</span></div>}
          {screen && <>
            <nav className="breadcrumb" aria-label="Breadcrumb"><span>Workspace</span><ChevronRight size={13} aria-hidden="true" />
              <span>{moduleTag(screen)}</span><ChevronRight size={13} aria-hidden="true" />
              <span aria-current="page">{screenTitle(screen)}</span>
              {meta?.releases.length ? <span className="release-chip">{releaseTag(screen)}</span> : null}</nav>
            <div className="page-title"><div><h1>{screenTitle(screen)}</h1><p>{ROUTES[screen].name}</p></div>
              <div className="inline-actions"><span className="outline-badge">{moduleTag(screen)}</span>
                <button type="button" className="secondary-button" onClick={() => setContract(true)}>
                  <FileSearch size={16} aria-hidden="true" />Screen contract</button></div></div>
            {tabs && <div className="view-tabs screen-tabs" role="tablist" aria-label="Related screens">
              {tabs.map(id => <button key={id} type="button" role="tab" aria-selected={id === screen}
                className={`view-tab${id === screen ? ' active' : ''}`} onClick={() => go(id)}>{tabLabel(id)}</button>)}</div>}
            {isReporting(screen) && <section className="report-filters" aria-label="Report filters">
              <label className="topbar-field"><span>Store / account</span>
                <select value={filter.store} onChange={e => setFilter({ store: e.target.value })}>
                  <option value="">All stores / accounts</option>
                  {stores.map(s => <option key={s.id} value={s.id}>{s.name} · {s.market}</option>)}
                </select></label>
              <label className="topbar-field"><span>Reporting period</span>
                <select value={filter.period} onChange={e => setFilter({ period: e.target.value, from: '', to: '' })}>
                  {PERIODS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select></label>
              {filter.period === 'custom' && <>
                <label className="topbar-field"><span>From</span><input type="date" value={filter.from}
                  onChange={e => setFilter({ from: e.target.value })} /></label>
                <label className="topbar-field"><span>To</span><input type="date" value={filter.to} min={filter.from || undefined}
                  onChange={e => setFilter({ to: e.target.value })} /></label></>}
              <label className="topbar-field"><span>Reporting currency</span>
                <select value={filter.currency} onChange={e => setFilter({ currency: e.target.value })}>
                  <option value="">{directory.reportingCurrency ? `${directory.reportingCurrency} (workspace)` : 'Workspace default'}</option>
                  {currencies.filter(c => c !== directory.reportingCurrency).map(c => <option key={c} value={c}>{c}</option>)}
                </select></label>
            </section>}
            <DataQualityBar workspace={workspace} preview={preview} onSessionExpired={onSessionExpired} go={go}
              note="Sign in to a workspace to see source freshness; each figure shows its own flags" />
          </>}
          {children}
          <footer className="app-footer"><span>Rama Commerce Intelligence</span>
            <span>{meta ? [...meta.features].slice(0, 6).join(' / ') : 'Missing data is never shown as zero'}</span></footer>
        </main>
      </div>
    </div>
    <CommandPalette open={searching} onClose={() => setSearching(false)}
      onPick={id => { setSearching(false); go(id); }} />
    {screen && meta && <Dialog open={contract} title={`Screen contract · ${screen}`} onClose={() => setContract(false)}>
      <div className="contract-body">
        <dl>
          <dt>Register name</dt><dd>{ROUTES[screen].name}</dd>
          <dt>Route</dt><dd><code>{pathFor(screen)}</code></dd>
          <dt>Release</dt><dd>{releaseTag(screen) || '—'}</dd>
          <dt>Work packages</dt><dd>{meta.wps.join(', ') || '—'}</dd>
          <dt>Features</dt><dd>{meta.features.map(f => meta.conditional.includes(f) ? `${f} (conditional)` : f).join(', ') || '—'}</dd>
          <dt>Requirements</dt><dd>{meta.reqs.join(', ') || '—'}</dd>
          <dt>Calculations</dt><dd>{meta.calcs.join(', ') || '—'}</dd>
        </dl>
        <p className="tiny">All requirements remain unaccepted until their work package passes its gates.</p>
      </div></Dialog>}
  </LineageContext.Provider></FilterContext.Provider>;
}
