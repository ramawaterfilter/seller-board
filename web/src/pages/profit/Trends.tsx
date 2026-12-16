import { useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { EmptyState, ErrorState } from '../../components/ui';
import { profitPath, useApiGet, type TrendValue, type Trends as TrendsBody } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { download, type XlsxCell } from '../../xlsx';
import { heatLevel } from './format';
import { MoneyText } from '../../components/atoms/Money';
import { multiple, percent, signedPercent } from '../../utils/format';

/* Product trends (SCR-015, REQ-014): one metric per product and month, the all-products row,
   a run-rate forecast for the current month (CALC-045, an estimate, never added to actuals)
   and an optional comparison window (REQ-118; ratios compare in points). Every value comes
   from the API; sparkline geometry is the only number conversion here. */
export const TREND_METRICS: [string, string][] = [
  ['sales', 'Sales incl. tax'], ['net_sales', 'Net sales ex. tax'], ['orders', 'Orders'], ['units', 'Net units'],
  ['returned_units', 'Returned quantity'], ['ad_cost', 'Advertising cost'], ['cogs', 'Cost of goods'],
  ['expenses', 'Expenses'], ['gross_profit', 'Gross profit'], ['net_profit', 'Net profit'],
  ['np_margin', 'Net margin · ex. tax'], ['gp_margin', 'Gross margin · ex. tax'], ['roi', 'ROI'], ['aov', 'Average order value'],
  ['roas', 'Blended ROAS'], ['poas', 'POAS'], ['tacos', 'TACoS'], ['pct_refunds', 'Refund rate'],
];
const MULTIPLES = new Set(['roas', 'poas', 'mer']);

function Value({ v, metric, currency }: { v: TrendValue | undefined; metric: string; currency: string }) {
  if (v === null || v === undefined) return <span aria-label="unavailable">—</span>;
  if (typeof v === 'object') return <MoneyText value={v} />;
  if (typeof v === 'number') return <>{v}</>;
  if (metric === 'aov') return <MoneyText value={{ amount: v, currency }} />;
  return <>{MULTIPLES.has(metric) ? multiple(v) : percent(v)}</>;
}

/** Ratio change in percentage points, rounded half-even at render only. */
const pp = (delta: string) =>
  `${new Decimal(delta).times(100).toDecimalPlaces(1, Decimal.ROUND_HALF_EVEN).toFixed(1)} pp`;

const amountOf = (v: TrendValue | undefined): Decimal | null =>
  v === null || v === undefined ? null : new Decimal(typeof v === 'object' ? v.amount : v);

function Sparkline({ values, label }: { values: TrendValue[]; label: string }) {
  const nums = values.map(amountOf);
  const known = nums.filter((n): n is Decimal => n !== null);
  if (known.length < 2) return <span className="tiny muted">—</span>;
  const lo = Decimal.min(...known), hi = Decimal.max(...known);
  const span = hi.minus(lo);
  const pts = nums.map((n, i) => n === null ? null
    : `${(i / (nums.length - 1)) * 96 + 2},${span.isZero() ? 12 : 22 - n.minus(lo).dividedBy(span).times(20).toNumber()}`);
  return <svg className="sparkline" viewBox="0 0 100 24" role="img" aria-label={`${label} trend`}>
    <polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={pts.filter(Boolean).join(' ')} /></svg>;
}

export function Trends({ workspace, preview, onSessionExpired }: { workspace: string; preview: boolean; onSessionExpired: () => void }) {
  const { filter } = useReportFilter();
  const [metric, setMetric] = useState('sales');
  const [compare, setCompare] = useState<'none' | 'previous' | 'yoy'>('none');
  const [sort, setSort] = useState<'total' | 'label'>('total');
  const [heat, setHeat] = useState(false);
  const body = useApiGet<TrendsBody>(preview || !workspace ? null : profitPath('trends', filter, { metric, compare }),
    workspace, onSessionExpired);
  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load trends." /></section>;
  const data = body.data;
  const label = TREND_METRICS.find(([k]) => k === metric)?.[1] ?? metric;
  const [all, ...products] = data?.rows ?? [];
  const sorted = [...products].sort((a, b) => sort === 'label' ? a.label.localeCompare(b.label)
    : (amountOf(b.total) ?? new Decimal(-Infinity)).comparedTo(amountOf(a.total) ?? new Decimal(-Infinity)));
  const rows = all ? [all, ...sorted] : [];
  const currency = data?.currency ?? '';

  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    const cell = (v: TrendValue | undefined): XlsxCell => v === null || v === undefined ? null
      : typeof v === 'object' ? { num: v.amount } : typeof v === 'number' ? v : { num: v };
    const head = ['Product', 'SKU', 'Total', ...data.months, ...(data.forecast_month ? [`${data.forecast_month} forecast (estimate)`] : []),
      ...(data.compare ? ['Comparison', 'Change', 'Change %'] : [])];
    download(kind, `trends-${metric}-${data.from}-${data.to}`, 'Trends', [head, ...rows.map(r => [r.label, r.sku ?? '', cell(r.total),
      ...r.values.map(cell), ...(data.forecast_month ? [cell(r.forecast)] : []),
      ...(data.compare ? [cell(r.compare), cell(r.delta), cell(r.delta_pct)] : [])])]);
  }
  return <section className="panel data-table" aria-label="Product trends">
    <div className="table-toolbar">
      <label className="topbar-field"><span>Metric</span><select value={metric} onChange={e => setMetric(e.target.value)}>
        {TREND_METRICS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label className="topbar-field"><span>Compare</span><select value={compare} onChange={e => setCompare(e.target.value as typeof compare)}>
        <option value="none">Off</option><option value="previous">Previous period</option><option value="yoy">Same period last year</option></select></label>
      <label className="topbar-field"><span>Sort by</span><select value={sort} onChange={e => setSort(e.target.value as typeof sort)}>
        <option value="total">Total</option><option value="label">Product</option></select></label>
      <label className="tiny inline-check"><input type="checkbox" checked={heat} onChange={e => setHeat(e.target.checked)} /> Heatmap</label>
      <button type="button" className="secondary-button" onClick={() => exportAs('csv')} disabled={!data}><Download size={15} aria-hidden="true" />CSV</button>
      <button type="button" className="secondary-button" onClick={() => exportAs('xlsx')} disabled={!data}><Download size={15} aria-hidden="true" />XLSX</button>
    </div>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {body.loading && !data && <p role="status" className="loading-panel">Loading trends…</p>}
    {data && !data.months.length && <EmptyState title="No records in this period" detail="Missing history is not a confirmed zero." />}
    {data && data.months.length > 0 && <div className="table-scroll"><table className="trend-table">
      <caption className="sr-only">{label} per product and month, {data.from} to {data.to}, {currency}</caption>
      <thead><tr><th scope="col">Product</th><th scope="col">Monthly trend</th><th scope="col" className="numeric">Total</th>
        {data.months.map(m => <th key={m} scope="col" className="numeric">{m}</th>)}
        {data.forecast_month && <th scope="col" className="numeric">{data.forecast_month} forecast · est.</th>}
        {data.compare && <><th scope="col" className="numeric">{data.compare.from} – {data.compare.to}</th>
          <th scope="col" className="numeric">Change</th><th scope="col" className="numeric">Change %</th></>}</tr></thead>
      <tbody>{rows.map(r => {
        const max = r.values.reduce<Decimal>((m, v) => { const n = amountOf(v); return n ? Decimal.max(m, n.abs()) : m; }, new Decimal(0));
        return <tr key={r.key} className={r.key === 'all' ? 'total-row' : undefined}>
          <th scope="row">{r.label}{r.sku && <span className="tiny muted block">{r.sku}</span>}</th>
          <td><Sparkline values={r.values} label={r.label} /></td>
          <td className="numeric strong-cell"><Value v={r.total} metric={metric} currency={currency} /></td>
          {r.values.map((v, i) => <td key={data.months[i]} className={`numeric${heat && v && typeof v === 'object' ? ` heat-${heatLevel(v, max)}` : ''}`}>
            <Value v={v} metric={metric} currency={currency} /></td>)}
          {data.forecast_month && <td className="numeric muted"><Value v={r.forecast} metric={metric} currency={currency} /></td>}
          {data.compare && <><td className="numeric"><Value v={r.compare} metric={metric} currency={currency} /></td>
            <td className="numeric">{typeof r.delta === 'string' && metric !== 'aov'
              ? pp(r.delta) : <Value v={r.delta} metric={metric} currency={currency} />}</td>
            <td className="numeric">{signedPercent(r.delta_pct ?? null)}</td></>}
        </tr>;
      })}</tbody></table></div>}
    {data && <div className="table-footer"><span>{products.length} products · ratios use aggregated totals, not averages.</span>
      <span>{data.forecast_month ? 'Forecast is a run rate for the current month (estimate) and is excluded from totals.'
        : 'Forecast appears when the period ends today.'}</span></div>}
  </section>;
}
