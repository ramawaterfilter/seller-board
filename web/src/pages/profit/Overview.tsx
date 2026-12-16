import { useMemo, useState } from 'react';
import { CircleHelp, Download, Search } from 'lucide-react';
import { LineageButton } from '../../components/LineageDrawer';
import { Dialog, EmptyState, ErrorState } from '../../components/ui';
import { MorePopover } from '../../components/ui/MorePopover';
import { StatusBadge } from '../../components/ui/StatusBadge';
import {
  profitPath, useApiGet, type Metrics, type Products, type Summary, type Tile, type Tiles,
} from '../../profitApi';
import { PERIODS, useReportFilter } from '../../shell/filters';
import { download, type XlsxCell } from '../../xlsx';
import { progressPath, TargetRule, type ProgressItem } from '../Targets';
import { Flags } from './format';
import { MoneyText } from '../../components/atoms/Money';
import { multiple, percent, signedPercent } from '../../utils/format';

/* Business overview (SCR-120 / SCR-010 / SCR-016 / SCR-090): KPI strip, period tiles with
   the "More · P&L" popover (SCR-011) and the product performance table. Every number is a
   server value (/api/v1/profit/*); this screen performs no money arithmetic. */

const TILE_LABELS: Record<Tile['key'], string> = {
  today: 'Today', yesterday: 'Yesterday', mtd: 'Month to date', forecast: 'This month · forecast',
  last_month: 'Last month',
};
const TILE_TONES: Record<Tile['key'], string> = {
  today: 'today', yesterday: 'yesterday', mtd: 'mtd', forecast: 'forecast', last_month: 'lastmonth',
};
const GROUPS: [string, string][] = [['sku', 'Product / SKU'], ['store', 'Store / account'],
  ['entity', 'Entity'], ['channel', 'Sales channel']];
const COLUMNS: { id: string; label: string; cell: (m: Metrics) => React.ReactNode; csv: (m: Metrics) => string }[] = [
  { id: 'units', label: 'Net units', cell: m => m.units, csv: m => String(m.units) },
  { id: 'returned', label: 'Returned quantity', cell: m => m.returned_units, csv: m => String(m.returned_units) },
  { id: 'sales', label: 'Sales incl. tax', cell: m => <MoneyText value={m.sales} />, csv: m => m.sales?.amount ?? '' },
  { id: 'ad_cost', label: 'Advertising cost', cell: m => <MoneyText value={m.ad_cost} />, csv: m => m.ad_cost?.amount ?? '' },
  { id: 'gross_profit', label: 'Gross profit', cell: m => <MoneyText value={m.gross_profit} />, csv: m => m.gross_profit?.amount ?? '' },
  { id: 'net_profit', label: 'Net profit', cell: m => <MoneyText value={m.net_profit} />, csv: m => m.net_profit?.amount ?? '' },
  { id: 'gp_margin', label: 'Gross margin · ex. tax', cell: m => percent(m.gp_margin), csv: m => m.gp_margin ?? '' },
  { id: 'roi', label: 'ROI', cell: m => percent(m.roi), csv: m => m.roi ?? '' },
];

export function Overview({ workspace, preview, onSessionExpired, lockedChannel }: {
  workspace: string; preview: boolean; onSessionExpired: () => void; lockedChannel?: string;
}) {
  const { filter: base, setFilter } = useReportFilter();
  const filter = lockedChannel ? { ...base, channel: lockedChannel === 'all' ? '' : lockedChannel } : base;
  const [groupBy, setGroupBy] = useState('sku');
  const [search, setSearch] = useState('');
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const [detail, setDetail] = useState<{ label: string; metrics: Metrics } | null>(null);
  const live = !preview && workspace;
  const summary = useApiGet<Summary>(live ? profitPath('summary', filter) : null, workspace, onSessionExpired);
  const tiles = useApiGet<Tiles>(live ? profitPath('tiles', filter) : null, workspace, onSessionExpired);
  const products = useApiGet<Products>(live ? profitPath('products', filter, { group_by: groupBy }) : null,
    workspace, onSessionExpired);
  // SCR-131 target rule on the MTD tile; no rule (and no error) when no target is set.
  const progress = useApiGet<{ items: ProgressItem[] }>(live ? progressPath(filter) : null, workspace, onSessionExpired);
  const targetFor = (metric: string) => progress.data?.items.find(i => i.metric === metric);

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (products.data?.items ?? []).filter(r => !needle
      || r.label.toLowerCase().includes(needle) || (r.sku ?? '').toLowerCase().includes(needle));
  }, [products.data, search]);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const visible = COLUMNS.filter(c => !hidden.has(c.id));

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load profit figures from the reporting API." /></section>;

  const m = summary.data?.metrics;
  const currency = summary.data?.currency ?? '';
  const periodLabel = PERIODS.find(([key]) => key === filter.period)?.[1] ?? filter.period;
  const kpis: [string, React.ReactNode, string, string][] = m ? [
    ['Sales incl. tax', <MoneyText value={m.sales} />, 'Selected dates', 'sales'],
    ['Net profit', <MoneyText value={m.net_profit} className="positive-figure" />, 'After recorded costs', 'net_profit'],
    ['NP margin · ex. tax', percent(m.np_margin), 'Profit / ex-tax sales', 'np_margin'],
    ['Orders', m.orders, `${m.units} net units`, 'orders'],
    ['Blended ROAS', multiple(m.roas), 'Sales incl. tax / advertising', 'roas'],
    ['POAS', multiple(m.poas), 'Net profit / advertising', 'poas'],
    ['MER', multiple(m.mer), 'D2C only · B2B excluded', 'mer'],
  ] : [];

  function exportAs(kind: 'csv' | 'xlsx') {
    const cell = (v: string): XlsxCell => (/^-?\d+(\.\d+)?$/.test(v) ? { num: v } : v);
    download(kind, `product-performance-${summary.data?.from}-${summary.data?.to}`, 'Products', [
      ['Group', 'SKU', ...visible.map(c => c.label), 'Currency', 'Flags'],
      ...rows.map(r => [r.label, r.sku ?? '', ...visible.map(c => cell(c.csv(r.metrics))), currency, r.metrics.flags.join(' ')]),
    ]);
  }

  return <>
    {summary.error && <ErrorState message={summary.error} retry={summary.retry} />}
    {summary.data && <p className="scope-line">
      {summary.data.from} to {summary.data.to} · {filter.channel || 'All channels'} · {periodLabel} · {currency}
      {' '}<StatusBadge tone={m?.status === 'fresh' ? 'success' : 'warning'}
        label={m?.status === 'fresh' ? 'Complete' : 'Incomplete'} /> <Flags flags={m?.flags ?? []} /></p>}
    {summary.data && !summary.data.stores.length && <EmptyState title="No stores in this view"
      detail="Your access, or the entity / channel / store filters, leave no store to report on." />}

    <section className="kpi-grid" aria-label="Key figures" aria-busy={summary.loading}>
      {kpis.map(([label, value, hint, metric]) => <div className="kpi-item" key={label}>
        <button type="button" className="kpi-card" onClick={() => m && setDetail({ label, metrics: m })}>
          <span className="kpi-label">{label}</span><strong>{value}</strong>
          <span className="tiny muted">{hint}</span></button>
        <LineageButton metric={metric} label={label} /></div>)}
      {summary.loading && !m && <p role="status" className="tiny">Loading figures…</p>}
    </section>

    <section className="panel tiles-panel" aria-label="Period tiles">
      <div className="table-toolbar"><h2 className="panel-title">Period tiles</h2>
        {tiles.data && <span className="tiny muted">Today is {tiles.data.today} in the store timezone.
          Forecast is a monthly run rate, not a prediction.</span>}</div>
      {tiles.error && <ErrorState message={tiles.error} retry={tiles.retry} />}
      <div className="tile-grid">{(tiles.data?.tiles ?? []).map(tile => {
        const t = tile.metrics;
        return <section key={tile.key} className={`period-tile tile-${TILE_TONES[tile.key]}`}
          aria-label={`${TILE_LABELS[tile.key]} profit metrics`}>
          <div className="tile-heading"><h3>{TILE_LABELS[tile.key]}</h3>
            <span className="metric-flag">{tile.from} – {tile.to}</span></div>
          <div className="tile-metrics">
            <div className="metric tile-sales"><span>Sales incl. tax</span><strong><MoneyText value={t.sales} /></strong>
              <span className="tiny muted">{tile.key === 'forecast' ? 'Run rate on elapsed days'
                : tile.sales_vs_prior ? `${signedPercent(tile.sales_vs_prior.pct)}${tile.prior ? ` vs ${tile.prior.from}–${tile.prior.to}` : ''}`
                  : 'Comparison unavailable'}</span>
              {tile.key === 'mtd' && <TargetRule item={targetFor('sales')} label="Sales" />}</div>
            {([['Orders', t.orders], ['Net units', t.units], ['Returned quantity', t.returned_units],
              ['Advertising cost', <MoneyText value={t.ad_cost} />], ['Blended ROAS', multiple(t.roas)],
              ['Gross profit', <MoneyText value={t.gross_profit} />]] as [string, React.ReactNode][]).map(([label, value]) =>
              <div className="metric metric-row" key={label}><span>{label}</span><strong>{value}</strong></div>)}
            <div className="metric metric-row net-profit"><span>Net profit</span><strong><MoneyText value={t.net_profit} />
              {tile.key !== 'forecast' && <LineageButton metric="net_profit" label={`Net profit · ${TILE_LABELS[tile.key]}`} period={tile.key} />}</strong></div>
            {tile.key === 'mtd' && <TargetRule item={targetFor('net_profit')} label="Net profit" />}
            <Flags flags={t.flags} />
          </div>
          <div className="tile-actions">
            <MorePopover label="More · P&L"><dl className="popover-pnl">
              <dt>Net sales (ex tax)</dt><dd><MoneyText value={t.net_sales} /></dd>
              <dt>Cost of goods</dt><dd><MoneyText value={t.cogs} /></dd>
              <dt>Expenses</dt><dd><MoneyText value={t.expenses} /></dd>
              <dt>Gross margin</dt><dd>{percent(t.gp_margin)}</dd>
              <dt>Net margin</dt><dd>{percent(t.np_margin)}</dd>
              <dt>ROI</dt><dd>{percent(t.roi)}</dd><dt>TACOS</dt><dd>{percent(t.tacos)}</dd>
              <dt>AOV</dt><dd>{t.aov ? <MoneyText value={{ amount: t.aov, currency }} /> : '—'}</dd>
              <dt>% refunds (units)</dt><dd>{percent(t.pct_refunds)}</dd></dl></MorePopover>
            {tile.key !== 'forecast' && <button type="button" className="secondary-button"
              onClick={() => setFilter({ period: tile.key, from: '', to: '' })}>View period</button>}
          </div>
        </section>;
      })}</div>
    </section>

    <section className="panel data-table" aria-label="Product performance">
      <div className="table-toolbar">
        <h2 className="panel-title">Product performance</h2>
        <label className="search-field"><Search size={16} aria-hidden="true" /><span className="sr-only">Search products</span>
          <input placeholder="Product or SKU" value={search} onChange={e => { setSearch(e.target.value); setPage(0); }} /></label>
        <label className="topbar-field"><span>Group by</span>
          <select value={groupBy} onChange={e => { setGroupBy(e.target.value); setPage(0); }}>
            {GROUPS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <MorePopover label="Columns"><div className="column-list" role="group" aria-label="Visible columns">
          {COLUMNS.map(c => <label key={c.id} className="tiny"><input type="checkbox" checked={!hidden.has(c.id)}
            onChange={() => setHidden(prev => { const next = new Set(prev); if (next.has(c.id)) next.delete(c.id); else next.add(c.id); return next; })} /> {c.label}</label>)}
        </div></MorePopover>
        <button type="button" className="secondary-button" onClick={() => exportAs('csv')} disabled={!rows.length}>
          <Download size={15} aria-hidden="true" />CSV</button>
        <button type="button" className="secondary-button" onClick={() => exportAs('xlsx')} disabled={!rows.length}>
          <Download size={15} aria-hidden="true" />XLSX</button>
      </div>
      {products.error && <ErrorState message={products.error} retry={products.retry} />}
      <div className="table-scroll"><table>
        <caption className="sr-only">Product performance for {periodLabel}</caption>
        <thead><tr><th scope="col">{GROUPS.find(([v]) => v === groupBy)?.[1]}</th>
          {visible.map(c => <th key={c.id} scope="col" className="numeric">{c.label}</th>)}
          <th scope="col">Flags</th></tr></thead>
        <tbody>
          {rows.slice(page * pageSize, (page + 1) * pageSize).map(r => <tr key={r.key}>
            <th scope="row"><span className="row-title">{r.label}</span>{r.sku && <span className="tiny muted block">{r.sku}</span>}</th>
            {visible.map(c => <td key={c.id} className="numeric">{c.cell(r.metrics)}</td>)}
            <td><Flags flags={r.metrics.flags} /></td></tr>)}
          {!products.loading && !rows.length && <tr><td colSpan={visible.length + 2}>
            <EmptyState title="No records match these filters" detail="Missing history is not a confirmed zero." /></td></tr>}
        </tbody></table></div>
      <div className="table-footer"><span>{rows.length} groups · store-level fees and advertising are allocated by
        sales share; account-level adjustments stay in “Unallocated”.</span>
        <span className="inline-actions">
          <button type="button" className="secondary-button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="tiny">Page {page + 1} / {pages}</span>
          <button type="button" className="secondary-button" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button>
          <label className="topbar-field"><span>Rows per page</span><select value={pageSize}
            onChange={e => { setPageSize(Number(e.target.value)); setPage(0); }}>
            {[50, 100, 200].map(n => <option key={n} value={n}>{n}</option>)}</select></label>
        </span></div>
    </section>

    <div className="info-note"><CircleHelp size={17} aria-hidden="true" /><span>Amounts come from the reporting API in
      the selected reporting currency; missing costs or FX rates show “—” with a flag, never zero.</span></div>

    {detail && summary.data && <Dialog open title={detail.label} onClose={() => setDetail(null)}>
      <div className="contract-body"><dl>
        <dt>Period</dt><dd>{summary.data.from} to {summary.data.to}</dd>
        <dt>Currency</dt><dd>{summary.data.currency}</dd>
        <dt>Status</dt><dd>{detail.metrics.status === 'fresh' ? 'Complete' : 'Incomplete'}</dd>
        <dt>Flags</dt><dd><Flags flags={detail.metrics.flags} />{!detail.metrics.flags.length && 'None'}</dd>
        <dt>Stores</dt><dd>{summary.data.stores.map(s => `${s.name} (${s.currency})`).join(', ') || '—'}</dd>
        <dt>FX rates used</dt><dd>{summary.data.fx_rate_ids.length ? `${summary.data.fx_rate_ids.length} dated manual rates` : 'None (single currency)'}</dd>
        <dt>Data as of</dt><dd>{summary.data.data_as_of ?? 'No source records'}</dd>
      </dl><p className="tiny">Sources: ledger orders, refunds, fees and ad spend; COGS from cost batches effective on each order date.</p></div>
    </Dialog>}
  </>;
}
