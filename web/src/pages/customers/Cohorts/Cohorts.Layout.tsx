import { useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { Button, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type MoneyValue } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { percent } from '../../../utils/format';
import { download } from '../../../utils/xlsx';
import type { Cohort, CohortData, CohortsProps } from './Cohorts.Types';

/* Cohorts (WP-14, SCR-051): month cells stay IMMATURE until the calendar month has ended
   (REQ-171); CAC is all advertising in the cohort month (no attribution, v0.3). */
const number = (v: string | null) => (v === null ? '—' : new Decimal(v).toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2));
const cell = (v: string | MoneyValue | null) => (v === 'IMMATURE' ? <Text tone="muted" size="xs">Immature</Text>
  : v === null ? '—' : typeof v === 'object' ? <MoneyText value={v} /> : percent(v));

export function Cohorts({ workspace, preview, onSessionExpired }: CohortsProps) {
  const { filter } = useReportFilter();
  const [metric, setMetric] = useState('retention');
  const body = useApiGet<CohortData>(preview || !workspace ? null
    : profitPath('cohorts', filter, { metric }).replace('/profit/', '/customers/'), workspace, onSessionExpired);
  if (preview) return <Panel title="Cohort maturity and payback"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load customer economics" /></Panel>;
  const data = body.data;
  const width = Math.max(0, ...(data?.cohorts ?? []).map(c => c.cells.findIndex(x => x === 'IMMATURE')).filter(i => i >= 0)) + 1;
  const months = Array.from({ length: Math.min(width, 25) }, (_, i) => i);
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `cohorts-${metric}-${data.as_of}`, 'Cohorts', [
      ['Cohort', 'New buyers', 'Acquisition spend', 'CAC', 'Repeat rate', 'Median days to second purchase', 'Payback month',
        ...months.map(m => `Month ${m}`)],
      ...data.cohorts.map(c => [c.cohort, c.new_buyers, c.acquisition_spend ? { num: c.acquisition_spend.amount } : null,
        c.cac ? { num: c.cac.amount } : null, c.repeat_rate ? { num: c.repeat_rate } : null,
        c.median_days_to_second ? { num: c.median_days_to_second } : null, c.payback_month,
        ...months.map(m => { const v = c.cells[m]; return v === null || v === undefined ? null
          : typeof v === 'object' ? { num: v.amount } : v === 'IMMATURE' ? v : { num: v }; })])]);
  }
  const columns: DataColumn<Cohort>[] = [
    { key: 'cohort', header: 'Cohort', rowHeader: true, cell: c => c.cohort },
    { key: 'new', header: 'New buyers', align: 'right', cell: c => c.new_buyers },
    { key: 'cac', header: 'CAC', align: 'right', cell: c => <MoneyText value={c.cac} /> },
    { key: 'repeat', header: 'Repeat', align: 'right', cell: c => percent(c.repeat_rate) },
    { key: 'median', header: 'Median days to 2nd', align: 'right', cell: c => number(c.median_days_to_second) },
    { key: 'payback', header: 'Payback month', align: 'right',
      cell: c => (c.payback_flag === 'ZERO_CAC' ? '0 · no acquisition cost' : c.payback_month ?? '—') },
    ...months.map((m): DataColumn<Cohort> => ({ key: `m${m}`, header: `Month ${m}`, align: 'right', cell: c => cell(c.cells[m] ?? null) })),
  ];

  return <Panel title="Cohort maturity and payback" flush
    actions={<>
      <Field label="Cohort metric">{c => <Select {...c} value={metric} onChange={e => setMetric(e.target.value)}>
        <option value="retention">Retention</option><option value="sales">Cumulative sales per buyer</option>
        <option value="contribution">Cumulative contribution before ads</option></Select>}</Field>
      <div className="flex gap-2">{(['csv', 'xlsx'] as const).map(k => <Button key={k} variant="secondary" disabled={!data?.cohorts.length}
        icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs(k)}>{k.toUpperCase()}</Button>)}</div>
    </>}
    footer="Month cells stay immature until the calendar month has ended. CAC = all advertising in the cohort month ÷ new buyers (no attribution). Payback counts the acquisition month as month 1, on contribution before ads.">
    {body.error && <div className="px-4 pb-4 sm:px-5"><ErrorState message={body.error} retry={body.retry} /></div>}
    {(data || body.loading) && <DataTable caption={`Acquisition cohorts to ${data?.as_of ?? '—'}`} columns={columns}
      rows={data?.cohorts ?? []} rowKey={c => c.cohort} loading={body.loading && !data}
      empty={{ title: 'No buyers yet', detail: 'Cohorts appear once identified buyers place orders' }} />}
  </Panel>;
}
