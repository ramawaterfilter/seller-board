import { EmptyState, ErrorState } from '../../components/ui';
import { profitPath, useApiGet, type Pnl } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { MoneyText } from '../../components/atoms/Money';

/* Chart (SCR-012): Sales bars with a net-profit line per period, from /profit/pnl.
   String amounts become numbers only to place marks on the SVG; every label is the
   server's money string through <Money>. Missing values leave a gap, never a zero bar. */
const W = 960, H = 300, PAD = 36;

export function Chart({ workspace, preview, onSessionExpired }: {
  workspace: string; preview: boolean; onSessionExpired: () => void;
}) {
  const { filter } = useReportFilter();
  const days = filter.period === 'today' || filter.period === 'yesterday' || filter.period === 'mtd'
    || filter.period === 'last_month';
  const path = preview || !workspace ? null : profitPath('pnl', filter, { grain: days ? 'day' : 'month' });
  const pnl = useApiGet<Pnl>(path, workspace, onSessionExpired);
  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to chart figures from the reporting API." /></section>;
  const data = pnl.data;
  const line = (name: string) => data?.rows.find(r => r.line === name);
  const sales = line('sales'), net = line('net_profit');
  const toNumber = (v: { amount: string } | null | undefined) => (v ? Number(v.amount) : null);
  const values = [...(sales?.values ?? []), ...(net?.values ?? [])].map(toNumber).filter((v): v is number => v !== null);
  const top = Math.max(1, ...values), bottom = Math.min(0, ...values);
  const y = (v: number) => PAD + (top - v) / (top - bottom) * (H - 2 * PAD);
  const n = data?.columns.length ?? 0;
  const step = n ? (W - 2 * PAD) / n : 0;
  const points = (net?.values ?? []).map((v, i) => (toNumber(v) === null ? null : `${PAD + step * (i + 0.5)},${y(toNumber(v)!)}`));

  return <section className="panel chart-panel" aria-label="Sales and net profit chart">
    {pnl.error && <ErrorState message={pnl.error} retry={pnl.retry} />}
    {pnl.loading && !data && <p role="status" className="loading-panel">Loading chart…</p>}
    {data && !n && <EmptyState title="No records in this period" detail="Missing history is not a confirmed zero." />}
    {data && n > 0 && <>
      <div className="chart-legend"><span className="legend-swatch sales-swatch" aria-hidden="true" />Sales incl. tax
        <span className="legend-swatch profit-swatch" aria-hidden="true" />Net profit
        <span className="tiny muted">{data.from} to {data.to} · {data.currency} · by {data.grain}</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" className="chart-svg"
        aria-label={`Sales and net profit by ${data.grain}, ${data.columns.length} periods`}>
        <line x1={PAD} x2={W - PAD} y1={y(0)} y2={y(0)} className="chart-axis" />
        {(sales?.values ?? []).map((v, i) => {
          const value = toNumber(v);
          if (value === null) return null;
          return <rect key={data.columns[i]} x={PAD + step * i + step * 0.15} width={step * 0.7}
            y={Math.min(y(value), y(0))} height={Math.abs(y(0) - y(value))} className="chart-bar">
            <title>{data.columns[i]}</title></rect>;
        })}
        <polyline points={points.filter(Boolean).join(' ')} className="chart-line" fill="none" />
      </svg>
      <div className="table-scroll"><table>
        <caption className="sr-only">Chart values</caption>
        <thead><tr><th scope="col">Period</th><th scope="col" className="numeric">Sales incl. tax</th>
          <th scope="col" className="numeric">Net profit</th></tr></thead>
        <tbody>{data.columns.map((c, i) => <tr key={c}><th scope="row">{c}</th>
          <td className="numeric"><MoneyText value={sales?.values[i]} /></td>
          <td className="numeric"><MoneyText value={net?.values[i]} /></td></tr>)}</tbody></table></div>
    </>}
  </section>;
}
