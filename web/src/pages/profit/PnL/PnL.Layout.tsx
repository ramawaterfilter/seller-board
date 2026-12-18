import { useState } from 'react';
import Decimal from 'decimal.js';
import { Badge, Checkbox, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Flags, Panel } from '../../../components/molecules';
import { ToggleGroup } from '../../../components/molecules/ToggleGroup';
import { ReportTable, type ReportColumn } from '../../../components/organisms/ReportTable';
import { EmptyState, ErrorState } from '../../../components/templates';
import { LineageButton } from '../../../components/organisms';
import { profitPath, type Pnl, type PnlRow } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { percent, signedPercent } from '../../../utils/format';
import { heatLevel, LINE_LABELS, TOTAL_LINES } from '../../../utils/pnl';
import type { Basis, Compare, Grain, PnLProps } from './PnL.Types';

/* Profit & loss (SCR-013): Compat mode (signed lines summed in catalogue order) or the
   contribution view (CALC-013). Both give the same net profit by construction (GV-074). */
export function PnL({ workspace, preview, onSessionExpired }: PnLProps) {
  const { filter } = useReportFilter();
  const [basis, setBasis] = useState<Basis>('compat');
  const [grain, setGrain] = useState<Grain>('month');
  const [heat, setHeat] = useState(false);
  const [compare, setCompare] = useState<Compare>('none');
  const path = preview || !workspace ? null : profitPath('pnl', filter, { basis, grain, compare });
  const pnl = useApiGet<Pnl>(path, workspace, onSessionExpired);

  if (preview) return <Panel title="Profit and loss"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load the P&L from the reporting API" /></Panel>;
  const data = pnl.data;
  const label = (line: string) => LINE_LABELS[line] ?? line;
  // Heat tint per row against its largest magnitude (presentation only; the figure stays printed).
  const max = new Map((data?.rows ?? []).map(r => [r.line,
    r.values.reduce((m, v) => v ? Decimal.max(m, new Decimal(v.amount).abs()) : m, new Decimal(0))]));
  const columns: ReportColumn<PnlRow>[] = [
    { key: 'line', header: data ? `P&L line (${data.currency})` : 'P&L line', rowHeader: true, cell: r =>
      <span className="inline-flex items-center gap-1">{label(r.line)}<LineageButton metric={r.line} label={label(r.line)} basis={basis} /></span> },
    ...(data?.columns ?? []).map((c, i): ReportColumn<PnlRow> => ({ key: c, header: c, align: 'right',
      cell: r => <MoneyText value={r.values[i]} />, heat: r => (heat ? heatLevel(r.values[i], max.get(r.line)!) : null) })),
    { key: 'total', header: 'Total', align: 'right', cell: r => <Text weight="medium"><MoneyText value={r.total} /></Text> },
    ...(data?.compare ? [
      { key: 'compare', header: `${data.compare.from} – ${data.compare.to}`, align: 'right', cell: r => <MoneyText value={r.compare ?? null} /> },
      { key: 'delta', header: 'Change', align: 'right', cell: r => <MoneyText value={r.delta ?? null} /> },
      { key: 'delta_pct', header: 'Change %', align: 'right', cell: r => signedPercent(r.delta_pct ?? null) },
    ] as ReportColumn<PnlRow>[] : []),
  ];

  return <Panel title="Profit and loss" flush
    actions={<>
      <ToggleGroup label="P&L view" value={basis} onChange={setBasis} options={[['compat', 'Compat mode'], ['cm', 'Contribution view']]} />
      <Field label="Period granularity">{control => <Select {...control} value={grain} onChange={e => setGrain(e.target.value as Grain)}>
        <option value="month">Month</option><option value="day">Day (up to 93 days)</option></Select>}</Field>
      <Field label="Compare">{control => <Select {...control} value={compare} onChange={e => setCompare(e.target.value as Compare)}>
        <option value="none">Off</option><option value="previous">Previous period</option>
        <option value="yoy">Same period last year</option></Select>}</Field>
      <Checkbox label="Row heatmap" checked={heat} onChange={e => setHeat(e.target.checked)} />
      {data && <span className="inline-flex min-h-11 flex-wrap items-center gap-1"><Badge tone={data.metrics.status === 'fresh' ? 'success' : 'warning'}
        label={data.metrics.status === 'fresh' ? 'Complete' : 'Incomplete'} /><Flags flags={data.metrics.flags} /></span>}
    </>}
    footer={data && <div className="flex flex-wrap justify-between gap-2">
      <span>Net margin {percent(data.metrics.np_margin)} · ROI {percent(data.metrics.roi)} · {data.metrics.orders} orders · {data.metrics.units} units</span>
      <span>{basis === 'compat' ? 'Costs are negative and summed in line order; shipping costs and expenses appear once their profiles exist'
        : 'Net sales exclude output tax; advertising is deducted after contribution'}</span></div>}>
    {pnl.error && <div className="px-4 pb-4"><ErrorState message={pnl.error} retry={pnl.retry} /></div>}
    {(data || !pnl.error) && <ReportTable columns={columns} rows={data?.columns.length ? data.rows : []} rowKey={r => r.line}
      caption={data ? `Profit and loss, ${basis === 'compat' ? 'compat mode' : 'contribution view'}, ${data.from} to ${data.to}, ${data.currency}` : 'Profit and loss'}
      loading={pnl.loading && !data} rowTone={r => (TOTAL_LINES.has(r.line) ? 'total' : undefined)}
      empty={{ title: 'No records in this period', detail: 'Missing history is not a confirmed zero balance' }} />}
  </Panel>;
}
