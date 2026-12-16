import { useState } from 'react';
import Decimal from 'decimal.js';
import { LineageButton } from '../../components/LineageDrawer';
import { EmptyState, ErrorState } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { profitPath, useApiGet, type Pnl } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { Flags, heatLevel, LINE_LABELS, TOTAL_LINES } from './format';
import { MoneyText } from '../../components/atoms/Money';
import { percent, signedPercent } from '../../utils/format';

/* Profit & loss (SCR-013): Compat mode (signed lines summed in catalogue order) or the
   contribution view (CALC-013). Both give the same net profit by construction (GV-074). */
export function PnL({ workspace, preview, onSessionExpired }: {
  workspace: string; preview: boolean; onSessionExpired: () => void;
}) {
  const { filter } = useReportFilter();
  const [basis, setBasis] = useState<'compat' | 'cm'>('compat');
  const [grain, setGrain] = useState<'month' | 'day'>('month');
  const [heat, setHeat] = useState(false);
  const [compare, setCompare] = useState<'none' | 'previous' | 'yoy'>('none');
  const path = preview || !workspace ? null : profitPath('pnl', filter, { basis, grain, compare });
  const pnl = useApiGet<Pnl>(path, workspace, onSessionExpired);

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load the P&L from the reporting API." /></section>;
  const data = pnl.data;
  return <section className="panel data-table" aria-label="Profit and loss">
    <div className="table-toolbar">
      <div className="table-tabs" role="group" aria-label="P&L view">
        <button type="button" aria-pressed={basis === 'compat'} onClick={() => setBasis('compat')}>Compat mode</button>
        <button type="button" aria-pressed={basis === 'cm'} onClick={() => setBasis('cm')}>Contribution view</button>
      </div>
      <label className="topbar-field"><span>Period granularity</span>
        <select value={grain} onChange={e => setGrain(e.target.value as 'month' | 'day')}>
          <option value="month">Month</option><option value="day">Day (up to 93 days)</option></select></label>
      <label className="topbar-field"><span>Compare</span>
        <select value={compare} onChange={e => setCompare(e.target.value as typeof compare)}>
          <option value="none">Off</option><option value="previous">Previous period</option>
          <option value="yoy">Same period last year</option></select></label>
      <label className="tiny inline-check"><input type="checkbox" checked={heat} onChange={e => setHeat(e.target.checked)} /> Row heatmap</label>
      {data && <span className="inline-actions"><StatusBadge tone={data.metrics.status === 'fresh' ? 'success' : 'warning'}
        label={data.metrics.status === 'fresh' ? 'Complete' : 'Incomplete'} /><Flags flags={data.metrics.flags} /></span>}
    </div>
    {pnl.error && <ErrorState message={pnl.error} retry={pnl.retry} />}
    {pnl.loading && !data && <p role="status" className="loading-panel">Loading P&amp;L…</p>}
    {data && !data.columns.length && <EmptyState title="No records in this period"
      detail="Missing history is not a confirmed zero balance." />}
    {data && data.columns.length > 0 && <div className="table-scroll"><table className="pnl-table">
      <caption className="sr-only">Profit and loss, {basis === 'compat' ? 'compat mode' : 'contribution view'}, {data.from} to {data.to}, {data.currency}</caption>
      <thead><tr><th scope="col">P&amp;L line ({data.currency})</th>
        {data.columns.map(c => <th key={c} scope="col" className="numeric">{c}</th>)}
        <th scope="col" className="numeric">Total</th>
        {data.compare && <><th scope="col" className="numeric">{data.compare.from} – {data.compare.to}</th>
          <th scope="col" className="numeric">Change</th><th scope="col" className="numeric">Change %</th></>}</tr></thead>
      <tbody>{data.rows.map(row => {
        const max = row.values.reduce((m, v) => v ? Decimal.max(m, new Decimal(v.amount).abs()) : m, new Decimal(0));
        return <tr key={row.line} className={TOTAL_LINES.has(row.line) ? 'total-row' : undefined}>
          <th scope="row">{LINE_LABELS[row.line] ?? row.line}
            <LineageButton metric={row.line} label={LINE_LABELS[row.line] ?? row.line} basis={basis} /></th>
          {row.values.map((value, i) => <td key={data.columns[i]}
            className={`numeric${heat ? ` heat-${heatLevel(value, max)}` : ''}`}><MoneyText value={value} /></td>)}
          <td className="numeric strong-cell"><MoneyText value={row.total} /></td>
          {data.compare && <><td className="numeric"><MoneyText value={row.compare ?? null} /></td>
            <td className="numeric"><MoneyText value={row.delta ?? null} /></td>
            <td className="numeric">{signedPercent(row.delta_pct ?? null)}</td></>}</tr>;
      })}</tbody></table></div>}
    {data && <div className="table-footer">
      <span>Net margin {percent(data.metrics.np_margin)} · ROI {percent(data.metrics.roi)} · {data.metrics.orders} orders · {data.metrics.units} units</span>
      <span>{basis === 'compat' ? 'Costs are negative and summed in line order; Shipping costs and expenses appear once their profiles exist.'
        : 'Net sales exclude output tax; advertising is deducted after contribution.'}</span></div>}
  </section>;
}
