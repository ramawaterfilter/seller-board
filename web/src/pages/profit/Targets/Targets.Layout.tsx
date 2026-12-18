import { useState, type ReactNode } from 'react';
import Decimal from 'decimal.js';
import { Copy, Lock, Upload } from 'lucide-react';
import { ApiError } from '../../../services/http';
import { Badge, Button, Input, MoneyText, Select, Text, Textarea } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { TargetRule, TargetStatus, type ProgressItem, type TargetValue } from '../../../components/molecules/TargetRule';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { AMOUNT_PATTERN } from '../../../services/costs';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { type ReportFilter } from '../../../utils/reportFilter';
import { signedPercent } from '../../../utils/format';
import { useRunner } from '../../../hooks/useRunner';
import type { Cell, Grid, ImportResult, Problem, Row, TargetsProps } from './Targets.Types';

/* SCR-131 Targets & budget vs actual (F-B15, REQ-082, CALC-107). Variance, variance % and status
   are server values; this screen sends targets as typed decimal strings and computes nothing. */

const VERSIONS: [string, string][] = [['budget', 'Budget'], ['forecast', 'Forecast'], ['stretch', 'Stretch']];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December'];
const UPLIFT = /^-?\d{1,3}(\.\d{1,2})?$/;
const monthName = (periodKey: string) => MONTHS[Number(periodKey.slice(5, 7)) - 1] ?? periodKey;
const scopeEntity = (f: ReportFilter) => (f.entity === 'consolidated' ? '' : f.entity);
const AMOUNT = new RegExp(AMOUNT_PATTERN);
/** MTD target progress for the shared filters (the Business overview MTD tile asks the same). */
const progressPath = (f: ReportFilter) =>
  `/targets/progress?${new URLSearchParams({ period: 'mtd', entity: scopeEntity(f), channel: f.channel })}`;
const PROBLEMS: DataColumn<Problem & { i: number }>[] = [
  { key: 'row', header: 'Row', rowHeader: true, cell: p => p.row },
  { key: 'field', header: 'Field', cell: p => p.field },
  { key: 'problem', header: 'Problem', cell: p => p.message },
];

function ValueText({ value }: { value: TargetValue }) {
  if (value && 'count' in value) return <span>{value.count}</span>;
  return <MoneyText value={value} />;
}
const negative = (v: TargetValue) => !!v && ('count' in v ? v.count < 0 : v.amount.startsWith('-'));

/** Target / actual / variance / status pairs of one month (or the MTD card). */
function CellList({ items }: { items: [string, ReactNode][] }) {
  return <dl className="m-0 grid min-w-36 grid-cols-2 gap-x-2 gap-y-0.5">{items.map(([k, v]) => <div key={k} className="contents">
    <dt><Text size="xs" tone="muted">{k}</Text></dt><dd className="m-0 text-right"><Text tabular>{v}</Text></dd></div>)}</dl>;
}

function defaultYear() {
  // Financial year starts in April; only picks the initial option of the year select.
  const today = new Date();
  return today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
}

export function Targets({ workspace, preview, onSessionExpired, csrf, readOnly }: TargetsProps) {
  const { filter } = useReportFilter();
  const [year, setYear] = useState(defaultYear);
  const [version, setVersion] = useState('budget');
  const [uplift, setUplift] = useState('10');
  const [csv, setCsv] = useState('');
  const [validated, setValidated] = useState('');
  const [result, setResult] = useState<ImportResult | null>(null);
  const [notice, setNotice] = useState('');
  const live = !preview && workspace;
  const query = new URLSearchParams({ year: String(year), version, entity: scopeEntity(filter), channel: filter.channel });
  const grid = useApiGet<Grid>(live ? `/targets?${query}` : null, workspace, onSessionExpired);
  const progress = useApiGet<{ items: ProgressItem[] }>(live ? progressPath(filter) : null, workspace, onSessionExpired);
  const reload = () => { grid.retry(); progress.retry(); };
  const { busy, error, run } = useRunner(onSessionExpired, reload);

  if (preview) return <Panel title="Targets and budget vs actual"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load targets and actuals" /></Panel>;

  const g = grid.data;
  const canEdit = !readOnly && !!g && !g.locked;
  const post = <T,>(path: string, body: object) => send<T>('POST', path, workspace, csrf, body);

  function save(row: Row, cell: Cell, value: string, initial: string, valid: boolean) {
    if (!value || value === initial) return;
    if (!valid || !AMOUNT.test(value)) { setNotice(`Enter a target of 0 or more for ${row.label}, ${monthName(cell.period_key)} (up to 4 decimals).`); return; }
    setNotice('');
    void run(async () => {
      try {
        await send('PUT', '/targets', workspace, csrf, {
          scope_type: row.scope.type, legal_entity_id: row.scope.legal_entity_id, channel_code: row.scope.channel_code,
          metric_code: row.metric, period_key: cell.period_key, version, target_value: value, revision: cell.revision,
        });
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) reload(); // stale revision or locked version: show current
        throw err;
      }
    });
  }
  const importCsv = (validateOnly: boolean) => void run(async () => {
    const r = await post<ImportResult>('/targets/import', { content: csv, version, validate_only: validateOnly });
    setResult(r); setValidated(validateOnly && !r.problems.length ? csv : '');
  });
  const copyLastYear = () => void run(async () => {
    const r = await post<{ created: number }>('/targets/copy-last-year',
      { year, version, uplift_pct: new Decimal(uplift).dividedBy(100).toString() });
    setNotice(`${r.created} targets copied from last year.`);
  });
  const lock = () => {
    if (!window.confirm(`Lock the ${version} version for ${g?.label ?? year}? Locked targets can no longer be edited.`)) return;
    void run(() => post('/targets/lock', { year, version }));
  };

  const columns: DataColumn<Row>[] = g ? [
    { key: 'metric', header: 'Metric', rowHeader: true, cell: row => <>{row.label}
      {row.scope.channel_code && <Text block size="xs" tone="muted">{row.scope.channel_code}</Text>}</> },
    ...g.months.map((m, i): DataColumn<Row> => ({ key: m, header: `${monthName(m)} ${m.slice(0, 4)}`, cell: row => {
      const cell = row.months[i];
      const initial = cell.target ? ('count' in cell.target ? String(cell.target.count) : cell.target.amount) : '';
      return <CellList items={[
        ['Target', canEdit
          ? <Input key={`${cell.target_id}:${cell.revision}`} aria-label={`${row.label}, ${monthName(cell.period_key)}, target`}
            className="w-full text-right" inputMode="decimal" pattern={AMOUNT_PATTERN} defaultValue={initial} disabled={busy}
            onBlur={e => save(row, cell, e.currentTarget.value.trim(), initial, e.currentTarget.validity.valid)}
            onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
          : <ValueText value={cell.target} />],
        ['Actual', <ValueText value={cell.actual} />],
        ['Variance', <Text tone={negative(cell.variance) ? 'danger' : 'default'}>
          <ValueText value={cell.variance} />{cell.variance_pct != null && <> ({signedPercent(cell.variance_pct)})</>}</Text>],
        ['Status', <TargetStatus status={cell.status} />],
      ]} />;
    } })),
  ] : [];

  return <div className="flex flex-col gap-4">
    {(error || grid.error) && <ErrorState message={error || grid.error!} retry={error ? undefined : grid.retry} />}
    <Panel title={g?.label ?? `FY ${year}-${String(year + 1).slice(2)}`} description="Targets and budget vs actual" flush
      actions={<>
        <Field label="Financial year">{control => <Select {...control} value={year} onChange={e => setYear(Number(e.target.value))}>
          {[year - 1, year, year + 1].map(y => <option key={y} value={y}>FY {y}-{String(y + 1).slice(2)}</option>)}</Select>}</Field>
        <Field label="Version">{control => <Select {...control} value={version} onChange={e => setVersion(e.target.value)}>
          {VERSIONS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</Select>}</Field>
        {g?.locked && <span className="inline-flex min-h-11 items-center"><Badge tone="neutral" label="Locked · read only" /></span>}
        {canEdit && <>
          <Field label="Uplift %">{control => <Input {...control} inputMode="decimal" pattern={UPLIFT.source} value={uplift}
            onChange={e => setUplift(e.target.value.trim())} />}</Field>
          <Button variant="secondary" icon={<Copy size={16} aria-hidden="true" />} disabled={busy || !UPLIFT.test(uplift)}
            onClick={copyLastYear}>Copy last year +{uplift} %</Button>
          <Button variant="secondary" icon={<Lock size={16} aria-hidden="true" />} disabled={busy} onClick={lock}>Lock version</Button>
        </>}
      </>}>
      <div role="status" className="px-4 sm:px-5"><Text size="xs" tone="muted">{notice}</Text></div>
      {grid.loading && !g && <div role="status" className="px-4 pb-4 sm:px-5"><Text tone="muted">Loading targets…</Text></div>}
      {g && <div className="hidden sm:block" aria-busy={grid.loading}>
        <DataTable caption={`Targets vs actual, ${g.label}, ${version}, ${g.currency}`} columns={columns} rows={g.rows}
          rowKey={row => `${row.metric}:${row.scope.legal_entity_id}:${row.scope.channel_code}`}
          empty={{ title: 'No targets yet', detail: 'Import a CSV or copy last year to start this version' }} /></div>}
      {(progress.data?.items.length ?? 0) > 0 && <ul aria-label="Month to date progress" className="m-0 grid list-none gap-3 p-4 sm:hidden">
        {progress.data!.items.map(item => {
          const label = g?.rows.find(r => r.metric === item.metric)?.label ?? item.metric;
          return <li key={item.metric}><Panel title={label}>
            <CellList items={[['Target', <ValueText value={item.target} />], ['Actual', <ValueText value={item.actual} />]]} />
            <TargetRule item={item} label={label} />{!item.target && <Text size="xs" tone="muted">No target set</Text>}</Panel></li>;
        })}</ul>}
      {g && progress.data && !progress.data.items.length && <div className="sm:hidden">
        <EmptyState title="No targets yet" detail="Import a CSV or copy last year to start this version" /></div>}
    </Panel>

    {canEdit && <Panel title="Import targets (CSV)" footer={`Validation writes nothing; applying sets the ${version} targets of each row`}>
      <div className="flex flex-col gap-3">
        <Field label="CSV file">{control => <Input {...control} type="file" accept=".csv,text/csv"
          onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(t => { setCsv(t); setResult(null); }); }} />}</Field>
        <Field label="CSV content">{control => <Textarea {...control} mono rows={4} value={csv}
          placeholder="metric,period_key,target,entity_id,channel" onChange={e => { setCsv(e.target.value); setResult(null); }} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy || !csv} onClick={() => importCsv(true)}>Validate rows</Button>
          <Button icon={<Upload size={16} aria-hidden="true" />} disabled={busy || !validated || validated !== csv}
            onClick={() => importCsv(false)}>Apply targets</Button>
        </div>
      </div>
    </Panel>}
    {result && <div role="status"><Panel title="Import result" flush={result.problems.length > 0}
      description={`${result.rows} rows · ${result.problems.length} problems${result.applied ? ' · targets applied' : ''}`}>
      {result.problems.length > 0 && <DataTable caption="Problems" columns={PROBLEMS} rows={result.problems.map((p, i) => ({ ...p, i }))}
        rowKey={p => String(p.i)} />}
    </Panel></div>}
  </div>;
}
