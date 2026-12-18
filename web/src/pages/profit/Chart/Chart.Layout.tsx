import { MoneyText, Text } from '../../../components/atoms';
import { Panel } from '../../../components/molecules';
import { DataTable } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type Pnl } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import type { ChartProps } from './Chart.Types';

/* Chart (SCR-012): Sales bars with a net-profit line per period, from /profit/pnl.
   String amounts become numbers only to place marks on the SVG; every label is the
   server's money string through <Money>. Missing values leave a gap, never a zero bar.
   Marks take their colour from the chart tokens (one accent per series). */
const W = 960, H = 300, PAD = 36;
const SALES = { fill: 'var(--chart-1)', opacity: 0.75 };
const PROFIT = { stroke: 'var(--chart-2)', strokeWidth: 2.5 };

function Swatch({ color }: { color: string }) {
  return <svg width="12" height="12" aria-hidden="true"><rect width="12" height="12" rx="3" style={{ fill: color }} /></svg>;
}

export function Chart({ workspace, preview, onSessionExpired }: ChartProps) {
  const { filter } = useReportFilter();
  const days = filter.period === 'today' || filter.period === 'yesterday' || filter.period === 'mtd'
    || filter.period === 'last_month';
  const path = preview || !workspace ? null : profitPath('pnl', filter, { grain: days ? 'day' : 'month' });
  const pnl = useApiGet<Pnl>(path, workspace, onSessionExpired);
  if (preview) return <Panel title="Sales and net profit"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to chart figures from the reporting API" /></Panel>;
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
  const periods = data?.columns.map((c, i) => ({ c, i })) ?? [];

  return <Panel title="Sales and net profit" description={data && n > 0 && <span className="inline-flex flex-wrap items-center gap-2">
    <Swatch color="var(--chart-1)" />Sales incl. tax<Swatch color="var(--chart-2)" />Net profit
    <Text tone="muted" size="xs">{data.from} to {data.to} · {data.currency} · by {data.grain}</Text></span>}>
    <div className="flex flex-col gap-3">
      {pnl.error && <ErrorState message={pnl.error} retry={pnl.retry} />}
      {pnl.loading && !data && <div role="status"><Text tone="muted">Loading chart…</Text></div>}
      {data && !n && <EmptyState title="No records in this period" detail="Missing history is not a confirmed zero" />}
      {data && n > 0 && <>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" width="100%"
          aria-label={`Sales and net profit by ${data.grain}, ${data.columns.length} periods`}>
          <line x1={PAD} x2={W - PAD} y1={y(0)} y2={y(0)} style={{ stroke: 'var(--border-strong)', strokeWidth: 1 }} />
          {(sales?.values ?? []).map((v, i) => {
            const value = toNumber(v);
            if (value === null) return null;
            return <rect key={data.columns[i]} x={PAD + step * i + step * 0.15} width={step * 0.7}
              y={Math.min(y(value), y(0))} height={Math.abs(y(0) - y(value))} style={SALES}>
              <title>{data.columns[i]}</title></rect>;
          })}
          {/* a missing period breaks the line: no straight segment across unknown profit */}
          {points.reduce<string[][]>((runs, pt) => (pt === null ? runs.push([]) : runs[runs.length - 1].push(pt), runs), [[]])
            .filter(run => run.length).map(run =>
              <polyline key={run[0]} points={run.join(' ')} fill="none" style={PROFIT} />)}
        </svg>
        <DataTable caption="Chart values" rows={periods} rowKey={p => p.c} columns={[
          { key: 'period', header: 'Period', rowHeader: true, cell: p => p.c },
          { key: 'sales', header: 'Sales incl. tax', align: 'right', cell: p => <MoneyText value={sales?.values[p.i]} /> },
          { key: 'net', header: 'Net profit', align: 'right', cell: p => <MoneyText value={net?.values[p.i]} /> },
        ]} />
      </>}
    </div>
  </Panel>;
}
