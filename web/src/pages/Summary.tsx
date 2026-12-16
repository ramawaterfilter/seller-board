import { useEffect, useState, type ReactNode } from 'react';
import Decimal from 'decimal.js';
import { api, ApiError } from '../api';
import { EmptyState, ErrorState, StaleBadge } from '../components/ui';
import { ViewTabs } from '../components/ui/ViewTabs';
import { profitPath, type Metrics, type MoneyValue, type Pnl, type Summary } from '../profitApi';
import { useReportFilter } from '../shell/filters';
import { Flags, LINE_LABELS, TOTAL_LINES } from './profit/format';
import { MoneyText } from '../components/atoms/Money';
import { signedPercent } from '../utils/format';

/* Summary dashboard, all accounts (SCR-003, F-A05, REQ-005). One /profit/pnl call per account
   plus one consolidated call (the Total); a source-currency /profit/summary per account whose
   currency differs from the reporting currency. Every amount is a server value: this screen
   converts nothing and sums nothing (CALC-013, CALC-026). */

interface Store {
  id: string; name: string; channel: string; market: string; currency: string;
  active: boolean; legal_entity_id: string | null;
}
interface Account { store: Store; pnl: Pnl; source: Summary | null }
interface Loaded { accounts: Account[]; total: Pnl }

const VIEWS = ['Tiles', 'Chart', 'P&L'];
const EXTRA = { grain: 'month', basis: 'compat', compare: 'previous' };
const DAY_MS = 24 * 60 * 60 * 1000;
type MoneyKey = 'sales' | 'ad_cost' | 'gross_profit' | 'net_profit';
const TILES: { label: string; key: MoneyKey | 'orders' | 'units'; line?: string }[] = [
  { label: 'Sales', key: 'sales', line: 'sales' },
  { label: 'Orders', key: 'orders' },
  { label: 'Units', key: 'units' },
  { label: 'Advertising cost', key: 'ad_cost', line: 'advertising' },
  { label: 'Gross profit', key: 'gross_profit', line: 'gross_profit' },
  { label: 'Net profit', key: 'net_profit', line: 'net_profit' },
];

/** Net profit desc, unknown last; decimal comparison of the 4-dp strings (never floats). */
export function byNetProfit(a: Account, b: Account): number {
  const x = a.pnl.metrics.net_profit, y = b.pnl.metrics.net_profit;
  if (!x || !y) return x ? -1 : y ? 1 : 0;
  return new Decimal(y.amount).comparedTo(x.amount);
}

function priorText(pnl: Pnl, line?: string): string {
  let pct = line ? pnl.rows.find(r => r.line === line)?.delta_pct ?? null : null;
  if (pct == null) return '— vs prior';
  // ponytail: the compat advertising line is negative, so its ratio sign is flipped to read as spend change.
  if (line === 'advertising') pct = new Decimal(pct).neg().toString();
  return `${signedPercent(pct)} vs prior`;
}

function TileGroup({ id, title, detail, pnl, source, onOpen }: {
  id: string; title: string; detail: string; pnl: Pnl; source: Summary | null; onOpen?: () => void;
}) {
  const m: Metrics = pnl.metrics;
  const heading = `summary-${id}`;
  return <section className="period-tile" aria-labelledby={heading}>
    <details open>
      <summary className="tile-heading"><h3 id={heading}>{title}</h3>
        <span className="metric-flag">{detail}</span></summary>
      <div className="tile-metrics">
        {TILES.map(t => {
          const value = m[t.key];
          const money = typeof value === 'number' ? null : value;
          const src = source && typeof value !== 'number' ? source.metrics[t.key as MoneyKey] : undefined;
          const srcId = `${heading}-${t.key}-src`;
          return <div key={t.key} className={`metric${t.key === 'net_profit' ? ' net-profit' : ''}`}>
            <span>{t.label}</span>
            <strong aria-describedby={src ? srcId : undefined}>
              {typeof value === 'number' ? value : <MoneyText value={money} />}</strong>
            <span className="tiny muted">{priorText(pnl, t.line)}</span>
            {src && source && <span className="tiny muted" id={srcId}>
              ← <MoneyText value={src} /> in {source.currency}</span>}
          </div>;
        })}
        <Flags flags={m.flags} />
        {source && <p className="tiny muted">Converted to {pnl.currency} at the manual dated rate.</p>}
      </div>
      {onOpen && <div className="tile-actions"><button type="button" className="secondary-button" onClick={onOpen}>
        Open {title} dashboard</button></div>}
    </details>
  </section>;
}

export function SummaryDashboard({ workspace, preview, onSessionExpired, onOpenStore }: {
  workspace: string; preview: boolean; onSessionExpired: () => void; onOpenStore: (storeId: string) => void;
}) {
  const { filter } = useReportFilter();
  const [view, setView] = useState('Tiles');
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (preview || !workspace) return;
    const controller = new AbortController();
    const get = <T,>(path: string) => api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal });
    setData(null); setError('');
    (async () => {
      const scoped = (await get<{ stores: Store[] }>('/stores')).stores.filter(s => s.active
        && (filter.entity === 'consolidated' || s.legal_entity_id === filter.entity)
        && (!filter.channel || s.channel === filter.channel) && (!filter.store || s.id === filter.store));
      const [total, accounts] = await Promise.all([
        get<Pnl>(profitPath('pnl', filter, EXTRA)),
        Promise.all(scoped.map(async store => {
          const pnl = await get<Pnl>(profitPath('pnl', { ...filter, store: store.id }, EXTRA));
          const source = pnl.currency === store.currency ? null
            : await get<Summary>(profitPath('summary', { ...filter, store: store.id, currency: store.currency }));
          return { store, pnl, source };
        })),
      ]);
      setData({ total, accounts: accounts.sort(byNetProfit) });
    })().catch(err => {
      if (controller.signal.aborted) return;
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Unable to load the summary.');
    });
    return () => controller.abort();
  }, [workspace, preview, filter, attempt, onSessionExpired]);

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load the summary of all accounts from the reporting API." /></section>;
  if (error) return <ErrorState message={error} retry={() => setAttempt(n => n + 1)} />;
  if (!data) return <p role="status" className="panel loading-panel">Loading accounts…</p>;
  if (!data.accounts.length) return <section className="panel"><EmptyState title="No stores in this view"
    detail="Your access, or the entity / channel / store filters, leave no account to summarise." /></section>;

  const { total } = data;
  const shown = data.accounts.filter(a => !hidden.has(a.store.id));
  const stale = data.accounts.filter(a => a.pnl.data_as_of && Date.now() - Date.parse(a.pnl.data_as_of) > DAY_MS);
  const toggle = (id: string) => setHidden(prev => {
    const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next;
  });
  const lineTotal = (pnl: Pnl, line: string) => pnl.rows.find(r => r.line === line)?.total ?? null;

  let body: ReactNode;
  if (view === 'Tiles') {
    body = <div className="tile-grid">
      <TileGroup id="total" title="Total" detail={`All ${data.accounts.length} accounts · ${total.currency}`}
        pnl={total} source={null} />
      {shown.map(a => <TileGroup key={a.store.id} id={a.store.id} title={a.store.name}
        detail={`${a.store.channel} · ${a.store.market} · ${a.store.currency}`} pnl={a.pnl} source={a.source}
        onOpen={() => onOpenStore(a.store.id)} />)}
    </div>;
  } else if (view === 'Chart') {
    const net = (a: Account, month: string) => {
      const i = a.pnl.columns.indexOf(month);
      return i < 0 ? null : a.pnl.rows.find(r => r.line === 'net_profit')?.values[i] ?? null;
    };
    const cells = total.columns.flatMap(c => shown.map(a => net(a, c))).filter((v): v is MoneyValue => !!v);
    const max = cells.reduce((acc, v) => Decimal.max(acc, new Decimal(v.amount).abs()), new Decimal(0));
    // Presentation only: bar width as a share of the largest magnitude (like heatLevel); labels are <Money>.
    const width = (v: MoneyValue) => (max.isZero() ? 0
      : new Decimal(v.amount).abs().dividedBy(max).times(100).toDecimalPlaces(0).toNumber());
    body = total.columns.length ? <div className="table-scroll"><table>
      <caption className="sr-only">Monthly net profit per account, {total.currency}</caption>
      <thead><tr><th scope="col">Month</th>
        {shown.map(a => <th key={a.store.id} scope="col" className="numeric">{a.store.name}</th>)}</tr></thead>
      <tbody>{total.columns.map(month => <tr key={month}><th scope="row">{month}</th>
        {shown.map(a => {
          const v = net(a, month);
          return <td key={a.store.id} className="numeric">
            {v && <span className="legend-swatch profit-swatch" aria-hidden="true"
              style={{ display: 'block', width: `${width(v)}%` }} />}
            <MoneyText value={v} /></td>;
        })}</tr>)}</tbody></table></div>
      : <EmptyState title="No records in this period" detail="Missing history is not a confirmed zero." />;
  } else {
    body = <div className="table-scroll"><table className="pnl-table">
      <caption className="sr-only">Profit and loss by account, compat mode, {total.from} to {total.to}, {total.currency}</caption>
      <thead><tr><th scope="col">P&amp;L line ({total.currency})</th>
        {shown.map(a => <th key={a.store.id} scope="col" className="numeric">{a.store.name}</th>)}
        <th scope="col" className="numeric">Total</th></tr></thead>
      <tbody>{total.rows.map(row => <tr key={row.line} className={TOTAL_LINES.has(row.line) ? 'total-row' : undefined}>
        <th scope="row">{LINE_LABELS[row.line] ?? row.line}</th>
        {shown.map(a => <td key={a.store.id} className="numeric"><MoneyText value={lineTotal(a.pnl, row.line)} /></td>)}
        <td className="numeric strong-cell"><MoneyText value={row.total} /></td></tr>)}</tbody></table></div>;
  }

  return <section className="panel data-table" aria-label="Summary of all accounts">
    <div className="table-toolbar">
      <ViewTabs tabs={VIEWS} active={view} onSelect={setView} />
      <fieldset className="inline-actions"><legend className="tiny">Accounts</legend>
        {data.accounts.map(a => <label key={a.store.id} className="tiny inline-check">
          <input type="checkbox" checked={!hidden.has(a.store.id)} onChange={() => toggle(a.store.id)} /> {a.store.name}
        </label>)}</fieldset>
      <span className="inline-actions">
        <StaleBadge stale={stale.length > 0} freshLabel="Synced within 24 h" />
        {stale.length > 0 && <span className="tiny">Last sync over 24 h ago: {stale.map(a => a.store.name).join(', ')}</span>}
        <Flags flags={total.metrics.flags} />
      </span>
    </div>
    <p className="scope-line">{total.from} to {total.to} · {total.currency} · accounts sorted by net profit
      {hidden.size > 0 && ` · Total covers all ${data.accounts.length} accounts in the current filters`}</p>
    <div role="tabpanel" aria-label={view}>{body}</div>
  </section>;
}
