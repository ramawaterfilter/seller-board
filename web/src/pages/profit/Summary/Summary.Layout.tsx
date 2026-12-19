import { useContext, useEffect, useId, useState, type ReactNode } from 'react';
import Decimal from 'decimal.js';
import { api, ApiError } from '../../../services/http';
import { Badge, Button, Checkbox, MoneyText, Text } from '../../../components/atoms';
import { Flags, Panel, Tabs } from '../../../components/molecules';
import { MetricLine, MetricTile } from '../../../components/molecules/MetricTile';
import { ShareBar } from '../../../components/molecules/ShareBar';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { ReportTable, type ReportColumn } from '../../../components/organisms/ReportTable';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type Metrics, type MoneyValue, type Pnl, type PnlRow, type Summary } from '../../../services/profit';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { DirectoryContext } from '../../../hooks/useWorkspaceDirectory';
import { signedPercent } from '../../../utils/format';
import { LINE_LABELS, TOTAL_LINES } from '../../../utils/pnl';
import type { Account, Loaded, MoneyKey, Store, SummaryDashboardProps } from './Summary.Types';

/* Summary dashboard, all accounts (SCR-003, F-A05, REQ-005). One /profit/pnl call per account
   plus one consolidated call (the Total); a source-currency /profit/summary per account whose
   currency differs from the reporting currency. Every amount is a server value: this screen
   converts nothing and sums nothing (CALC-013, CALC-026). */

const VIEWS = [{ id: 'Tiles', label: 'Tiles' }, { id: 'Chart', label: 'Chart' }, { id: 'P&L', label: 'P&L' }];
const EXTRA = { grain: 'month', basis: 'compat', compare: 'previous' };
const DAY_MS = 24 * 60 * 60 * 1000;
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

function TileGroup({ title, detail, pnl, source, onOpen }: {
  title: string; detail: string; pnl: Pnl; source: Summary | null; onOpen?: () => void;
}) {
  const m: Metrics = pnl.metrics;
  const id = useId();
  return <MetricTile title={title} meta={detail} collapsible
    actions={onOpen && <Button variant="secondary" aria-label={`Open dashboard: ${title}`} onClick={onOpen}>Open dashboard</Button>}>
    {TILES.map(t => {
      const value = m[t.key];
      const src = source && typeof value !== 'number' ? source.metrics[t.key as MoneyKey] : undefined;
      const srcId = `${id}-${t.key}-src`;
      return <MetricLine key={t.key} label={t.label} emphasis={t.key === 'net_profit'} describedBy={src ? srcId : undefined}
        value={typeof value === 'number' ? value : <MoneyText value={value} />} detail={priorText(pnl, t.line)}
        extra={src && source && <span id={srcId}><Text size="xs" tone="muted">← <MoneyText value={src} /> in {source.currency}</Text></span>} />;
    })}
    <Flags flags={m.flags} />
    {source && <Text as="p" size="xs" tone="muted">Converted to {pnl.currency} at the manual dated rate</Text>}
  </MetricTile>;
}

export function SummaryDashboard({ workspace, preview, onSessionExpired, onOpenStore }: SummaryDashboardProps) {
  const { filter } = useReportFilter();
  const [view, setView] = useState('Tiles');
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  const directory = useContext(DirectoryContext);  // the shell's active stores (no second /stores)
  useEffect(() => {
    if (preview || !workspace || !directory.reportingCurrency) return;  // directory still loading
    const controller = new AbortController();
    const get = <T,>(path: string) => api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal });
    setData(null); setError('');
    (async () => {
      const scoped = (directory.stores as Store[]).filter(s => (filter.entity === 'consolidated' || s.legal_entity_id === filter.entity)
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
  }, [workspace, preview, filter, attempt, onSessionExpired, directory]);

  const title = 'Summary of all accounts';
  if (preview) return <Panel title={title}><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load the summary of all accounts from the reporting API" /></Panel>;
  if (error) return <ErrorState message={error} retry={() => setAttempt(n => n + 1)} />;
  if (!data) return <Panel title={title}><div role="status"><Text tone="muted">Loading accounts…</Text></div></Panel>;
  if (!data.accounts.length) return <Panel title={title}><EmptyState title="No stores in this view"
    detail="Your access, or the entity / channel / store filters, leave no account to summarise" /></Panel>;

  const { total } = data;
  const shown = data.accounts.filter(a => !hidden.has(a.store.id));
  const stale = data.accounts.filter(a => a.pnl.data_as_of && Date.now() - Date.parse(a.pnl.data_as_of) > DAY_MS);
  const toggle = (id: string) => setHidden(prev => {
    const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next;
  });
  const lineTotal = (pnl: Pnl, line: string) => pnl.rows.find(r => r.line === line)?.total ?? null;

  let body: ReactNode;
  if (view === 'Tiles') {
    body = <div className="grid gap-3 px-4 pb-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      <TileGroup title="Total" detail={`All ${data.accounts.length} accounts · ${total.currency}`} pnl={total} source={null} />
      {shown.map(a => <TileGroup key={a.store.id} title={a.store.name}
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
    const columns: DataColumn<string>[] = [
      { key: 'month', header: 'Month', rowHeader: true, cell: month => month },
      ...shown.map((a): DataColumn<string> => ({ key: a.store.id, header: a.store.name, align: 'right', cell: month => {
        const v = net(a, month);
        return <span className="flex flex-col gap-1">{v && <ShareBar segments={[{ key: 'net', percent: width(v), color: 2 }]} />}
          <MoneyText value={v} /></span>;
      } })),
    ];
    body = <DataTable caption={`Monthly net profit per account, ${total.currency}`} columns={columns} rows={total.columns}
      rowKey={month => month} empty={{ title: 'No records in this period', detail: 'Missing history is not a confirmed zero' }} />;
  } else {
    const columns: ReportColumn<PnlRow>[] = [
      { key: 'line', header: `P&L line (${total.currency})`, rowHeader: true, cell: row => LINE_LABELS[row.line] ?? row.line },
      ...shown.map((a): ReportColumn<PnlRow> => ({ key: a.store.id, header: a.store.name, align: 'right',
        cell: row => <MoneyText value={lineTotal(a.pnl, row.line)} /> })),
      { key: 'total', header: 'Total', align: 'right', cell: row => <Text weight="medium"><MoneyText value={row.total} /></Text> },
    ];
    body = <ReportTable caption={`Profit and loss by account, compat mode, ${total.from} to ${total.to}, ${total.currency}`}
      columns={columns} rows={total.rows} rowKey={row => row.line} rowTone={row => (TOTAL_LINES.has(row.line) ? 'total' : undefined)} />;
  }

  return <Panel title={title} flush
    description={<>{total.from} to {total.to} · {total.currency} · accounts sorted by net profit
      {hidden.size > 0 && ` · Total covers all ${data.accounts.length} accounts in the current filters`}</>}
    actions={<>
      <Tabs label="Views" tabs={VIEWS} active={view} onSelect={setView} />
      <div role="group" aria-label="Accounts" className="flex flex-wrap items-center gap-x-3">
        {data.accounts.map(a => <Checkbox key={a.store.id} label={a.store.name} checked={!hidden.has(a.store.id)}
          onChange={() => toggle(a.store.id)} />)}</div>
      <span className="inline-flex flex-wrap items-center gap-2">
        <Badge tone={stale.length > 0 ? 'warning' : 'success'} label={stale.length > 0 ? 'Stale data' : 'Synced within 24 h'} />
        {stale.length > 0 && <Text size="xs">Last sync over 24 h ago: {stale.map(a => a.store.name).join(', ')}</Text>}
        <Flags flags={total.metrics.flags} />
      </span>
    </>}>
    <div role="tabpanel" aria-label={view}>{body}</div>
  </Panel>;
}
