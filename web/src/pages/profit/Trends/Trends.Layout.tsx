import { useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { Button, Checkbox, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { ReportTable, type ReportColumn } from '../../../components/organisms/ReportTable';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type TrendRow, type TrendValue, type Trends as TrendsBody } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { multiple, percent, signedPercent } from '../../../utils/format';
import { heatLevel } from '../../../utils/pnl';
import { download, type XlsxCell } from '../../../utils/xlsx';
import { amountOf, Sparkline } from './Parts/Sparkline';
import type { TrendCompare, TrendSort, TrendsProps } from './Trends.Types';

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

export function Trends({ workspace, preview, onSessionExpired }: TrendsProps) {
  const { filter } = useReportFilter();
  const [metric, setMetric] = useState('sales');
  const [compare, setCompare] = useState<TrendCompare>('none');
  const [sort, setSort] = useState<TrendSort>('total');
  const [heat, setHeat] = useState(false);
  const body = useApiGet<TrendsBody>(preview || !workspace ? null : profitPath('trends', filter, { metric, compare }),
    workspace, onSessionExpired);
  if (preview) return <Panel title="Product trends"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load trends" /></Panel>;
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
  // Heat tint per row against its largest magnitude; money cells only.
  const max = new Map(rows.map(r => [r.key,
    r.values.reduce<Decimal>((m, v) => { const n = amountOf(v); return n ? Decimal.max(m, n.abs()) : m; }, new Decimal(0))]));
  const value = (v: TrendValue | undefined) => <Value v={v} metric={metric} currency={currency} />;
  const columns: ReportColumn<TrendRow>[] = [
    { key: 'product', header: 'Product', rowHeader: true, cell: r => <>{r.label}{r.sku && <Text block tone="muted" size="xs">{r.sku}</Text>}</> },
    { key: 'trend', header: 'Monthly trend', cell: r => <Sparkline values={r.values} label={r.label} /> },
    { key: 'total', header: 'Total', align: 'right', cell: r => <Text weight="medium">{value(r.total)}</Text> },
    ...(data?.months ?? []).map((m, i): ReportColumn<TrendRow> => ({ key: m, header: m, align: 'right', cell: r => value(r.values[i]),
      heat: r => { const v = r.values[i]; return heat && v && typeof v === 'object' ? heatLevel(v, max.get(r.key)!) : null; } })),
    ...(data?.forecast_month ? [{ key: 'forecast', header: `${data.forecast_month} forecast · est.`, align: 'right',
      cell: (r: TrendRow) => <Text tone="muted">{value(r.forecast)}</Text> } as ReportColumn<TrendRow>] : []),
    ...(data?.compare ? [
      { key: 'compare', header: `${data.compare.from} – ${data.compare.to}`, align: 'right', cell: r => value(r.compare) },
      { key: 'delta', header: 'Change', align: 'right', cell: r => typeof r.delta === 'string' && metric !== 'aov' ? pp(r.delta) : value(r.delta) },
      { key: 'delta_pct', header: 'Change %', align: 'right', cell: r => signedPercent(r.delta_pct ?? null) },
    ] as ReportColumn<TrendRow>[] : []),
  ];

  return <Panel title="Product trends" flush
    actions={<>
      <Field label="Metric">{control => <Select {...control} value={metric} onChange={e => setMetric(e.target.value)}>
        {TREND_METRICS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
      <Field label="Compare">{control => <Select {...control} value={compare} onChange={e => setCompare(e.target.value as TrendCompare)}>
        <option value="none">Off</option><option value="previous">Previous period</option><option value="yoy">Same period last year</option></Select>}</Field>
      <Field label="Sort by">{control => <Select {...control} value={sort} onChange={e => setSort(e.target.value as TrendSort)}>
        <option value="total">Total</option><option value="label">Product</option></Select>}</Field>
      <Checkbox label="Heatmap" checked={heat} onChange={e => setHeat(e.target.checked)} />
      <div role="group" aria-label="Export" className="flex gap-2">
        <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('csv')} disabled={!data}>CSV</Button>
        <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('xlsx')} disabled={!data}>XLSX</Button>
      </div>
    </>}
    footer={data && <div className="flex flex-wrap justify-between gap-2"><span>{products.length} products · ratios use aggregated totals, not averages</span>
      <span>{data.forecast_month ? 'Forecast is a run rate for the current month (estimate) and is excluded from totals'
        : 'Forecast appears when the period ends today'}</span></div>}>
    {body.error && <div className="px-4 pb-4"><ErrorState message={body.error} retry={body.retry} /></div>}
    {(data || !body.error) && <ReportTable columns={columns} rows={data?.months.length ? rows : []} rowKey={r => r.key}
      caption={data ? `${label} per product and month, ${data.from} to ${data.to}, ${currency}` : 'Product trends'}
      loading={body.loading && !data} rowTone={r => (r.key === 'all' ? 'total' : undefined)}
      empty={{ title: 'No records in this period', detail: 'Missing history is not a confirmed zero' }} />}
  </Panel>;
}
