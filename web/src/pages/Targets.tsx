import { useState } from 'react';
import Decimal from 'decimal.js';
import { Copy, Lock, Upload } from 'lucide-react';
import { ApiError } from '../api';
import { EmptyState, ErrorState, StatusBadge } from '../components/ui';
import { AMOUNT_PATTERN, send } from '../costsApi';
import { useApiGet, type MoneyValue } from '../profitApi';
import { useReportFilter, type ReportFilter } from '../shell/filters';
import { MoneyText } from '../components/atoms/Money';
import { percent, signedPercent } from '../utils/format';
import { useRunner } from '../hooks/useRunner';

/* SCR-131 Targets & budget vs actual (F-B15, REQ-082, CALC-107). Variance, variance % and status
   are server values; this screen sends targets as typed decimal strings and computes nothing. */

type Value = MoneyValue | { count: number } | null;
type Status = 'on_track' | 'at_risk' | 'off_track' | null;
interface Cell {
  period_key: string; target: Value; target_id: string | null; revision: number | null; actual: Value;
  variance: Value; variance_pct: string | null; status: Status;
}
interface Row {
  metric: string; label: string; months: Cell[];
  scope: { type: string; legal_entity_id: string | null; channel_code: string | null };
}
interface Grid { year: number; label: string; version: string; locked: boolean; currency: string; months: string[]; rows: Row[] }
export interface ProgressItem { metric: string; target: Value; actual: Value; progress: string | null; status: Status }
interface ImportResult { rows: number; problems: { row: number; field: string; code: string; message: string }[]; applied: unknown }

const VERSIONS: [string, string][] = [['budget', 'Budget'], ['forecast', 'Forecast'], ['stretch', 'Stretch']];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December'];
const STATUS: Record<NonNullable<Status>, ['success' | 'warning' | 'danger', string]> = {
  on_track: ['success', 'On track'], at_risk: ['warning', 'At risk'], off_track: ['danger', 'Off track'],
};
const monthName = (periodKey: string) => MONTHS[Number(periodKey.slice(5, 7)) - 1] ?? periodKey;
const scopeEntity = (f: ReportFilter) => (f.entity === 'consolidated' ? '' : f.entity);
const AMOUNT = new RegExp(AMOUNT_PATTERN);

/** MTD target progress for the shared filters (also used by the Business overview MTD tile). */
export const progressPath = (f: ReportFilter) =>
  `/targets/progress?${new URLSearchParams({ period: 'mtd', entity: scopeEntity(f), channel: f.channel })}`;

export function TargetStatus({ status }: { status: Status }) {
  if (!status) return <span>—</span>;
  const [tone, label] = STATUS[status];
  return <StatusBadge tone={tone} label={label} />;
}

function ValueText({ value }: { value: Value }) {
  if (value && 'count' in value) return <span>{value.count}</span>;
  return <MoneyText value={value} />;
}
const negative = (v: Value) => !!v && ('count' in v ? v.count < 0 : v.amount.startsWith('-'));

/** "Target 95%" text plus a thin bar; nothing when the metric has no target. */
export function TargetRule({ item, label }: { item: ProgressItem | undefined; label: string }) {
  if (!item?.target) return null;
  // Presentation only: bar width from the server ratio string, clamped to 0..100.
  const width = item.progress == null ? null
    : Decimal.max(0, Decimal.min(100, new Decimal(item.progress).times(100))).toDecimalPlaces(0).toNumber();
  return <div className="target-rule">
    <span>Target {percent(item.progress, 0)}</span>
    {width != null && <progress max={100} value={width} aria-label={`${label} target progress`} />}
    <TargetStatus status={item.status} />
  </div>;
}

function defaultYear() {
  // Financial year starts in April; only picks the initial option of the year select.
  const today = new Date();
  return today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
}

export function Targets({ workspace, preview, onSessionExpired, csrf, readOnly }: {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean;
}) {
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

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load targets and actuals." /></section>;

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

  return <>
    {(error || grid.error) && <ErrorState message={error || grid.error!} retry={error ? undefined : grid.retry} />}
    <section className="panel data-table" aria-label="Targets and budget vs actual" aria-busy={grid.loading}>
      <div className="table-toolbar">
        <h2 className="panel-title">{g?.label ?? `FY ${year}-${String(year + 1).slice(2)}`}</h2>
        <label className="topbar-field"><span>Financial year</span>
          <select value={year} onChange={e => setYear(Number(e.target.value))}>
            {[year - 1, year, year + 1].map(y => <option key={y} value={y}>FY {y}-{String(y + 1).slice(2)}</option>)}</select></label>
        <label className="topbar-field"><span>Version</span>
          <select value={version} onChange={e => setVersion(e.target.value)}>
            {VERSIONS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
        {g?.locked && <StatusBadge tone="neutral" label="Locked · read only" />}
        {canEdit && <>
          <label className="topbar-field"><span>Uplift %</span>
            <input inputMode="decimal" pattern="^-?\d{1,3}(\.\d{1,2})?$" value={uplift} onChange={e => setUplift(e.target.value.trim())} /></label>
          <button type="button" className="secondary-button" disabled={busy || !/^-?\d{1,3}(\.\d{1,2})?$/.test(uplift)} onClick={copyLastYear}>
            <Copy size={15} aria-hidden="true" />Copy last year +{uplift} %</button>
          <button type="button" className="secondary-button" disabled={busy} onClick={lock}>
            <Lock size={15} aria-hidden="true" />Lock version</button>
        </>}
      </div>
      <p role="status" className="tiny scope-line">{notice}</p>
      {g && <div className="table-scroll targets-table"><table>
        <caption className="sr-only">Targets vs actual, {g.label}, {version}, {g.currency}</caption>
        <thead><tr><th scope="col">Metric</th>
          {g.months.map(m => <th key={m} scope="col">{monthName(m)} {m.slice(0, 4)}</th>)}</tr></thead>
        <tbody>{g.rows.map(row => <tr key={`${row.metric}:${row.scope.legal_entity_id}:${row.scope.channel_code}`}>
          <th scope="row"><span className="row-title">{row.label}</span>
            {row.scope.channel_code && <span className="tiny block">{row.scope.channel_code}</span>}</th>
          {row.months.map(cell => {
            const initial = cell.target ? ('count' in cell.target ? String(cell.target.count) : cell.target.amount) : '';
            return <td key={cell.period_key}><dl className="target-cell">
              <dt>Target</dt><dd>{canEdit
                ? <input key={`${cell.target_id}:${cell.revision}`} aria-label={`${row.label}, ${monthName(cell.period_key)}, target`}
                  inputMode="decimal" pattern={AMOUNT_PATTERN} defaultValue={initial} disabled={busy}
                  onBlur={e => save(row, cell, e.currentTarget.value.trim(), initial, e.currentTarget.validity.valid)}
                  onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
                : <ValueText value={cell.target} />}</dd>
              <dt>Actual</dt><dd><ValueText value={cell.actual} /></dd>
              <dt>Variance</dt><dd className={negative(cell.variance) ? 'negative-figure' : undefined}>
                <ValueText value={cell.variance} />{cell.variance_pct != null && <> ({signedPercent(cell.variance_pct)})</>}</dd>
              <dt>Status</dt><dd><TargetStatus status={cell.status} /></dd>
            </dl></td>;
          })}</tr>)}
          {!g.rows.length && <tr><td colSpan={g.months.length + 1}>
            <EmptyState title="No targets yet" detail="Import a CSV or copy last year to start this version." /></td></tr>}
        </tbody></table></div>}
      {(progress.data?.items.length ?? 0) > 0 && <ul className="target-cards" aria-label="Month to date progress">
        {progress.data!.items.map(item => {
          const label = g?.rows.find(r => r.metric === item.metric)?.label ?? item.metric;
          return <li key={item.metric} className="panel target-card"><h3>{label}</h3>
            <dl className="target-cell"><dt>Target</dt><dd><ValueText value={item.target} /></dd>
              <dt>Actual</dt><dd><ValueText value={item.actual} /></dd></dl>
            <TargetRule item={item} label={label} />{!item.target && <span className="tiny">No target set</span>}</li>;
        })}</ul>}
    </section>

    {canEdit && <section className="panel batch-form" aria-label="Import targets">
      <h2 className="panel-title">Import targets (CSV)</h2>
      <label className="topbar-field"><span>CSV file</span><input type="file" accept=".csv,text/csv"
        onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(t => { setCsv(t); setResult(null); }); }} /></label>
      <label className="topbar-field wide-field"><span>CSV content</span><textarea rows={4} value={csv}
        placeholder="metric,period_key,target,entity_id,channel" onChange={e => { setCsv(e.target.value); setResult(null); }} /></label>
      <button type="button" className="secondary-button" disabled={busy || !csv} onClick={() => importCsv(true)}>Validate rows</button>
      <button type="button" className="primary-button" disabled={busy || !validated || validated !== csv} onClick={() => importCsv(false)}>
        <Upload size={16} aria-hidden="true" />Apply targets</button>
      <p className="tiny">Validation writes nothing; applying sets the {version} targets of each row.</p>
    </section>}
    {result && <section className="panel data-table" role="status" aria-label="Import result">
      <div className="table-toolbar"><h2 className="panel-title">
        {`${result.rows} rows · ${result.problems.length} problems${result.applied ? ' · targets applied' : ''}`}</h2></div>
      {result.problems.length > 0 && <div className="table-scroll"><table><caption className="sr-only">Problems</caption>
        <thead><tr><th scope="col">Row</th><th scope="col">Field</th><th scope="col">Problem</th></tr></thead>
        <tbody>{result.problems.map((p, i) => <tr key={i}><th scope="row">{p.row}</th><td>{p.field}</td>
          <td>{p.message} <span className="tiny">({p.code})</span></td></tr>)}</tbody></table></div>}
    </section>}
  </>;
}
