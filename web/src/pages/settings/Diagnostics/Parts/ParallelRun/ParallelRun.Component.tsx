import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { CheckCircle2, CircleDashed, Plus, RefreshCw, Upload } from 'lucide-react';
import { ApiError } from '../../../../../services/http';
import { Badge, Button, Input, Money, Select, Text, Textarea } from '../../../../../components/atoms';
import { Field, Notice, Panel } from '../../../../../components/molecules';
import { DataTable, type DataColumn } from '../../../../../components/organisms';
import { EmptyState, ErrorState } from '../../../../../components/templates';
import { When } from '../../../../../components/ui';
import { send } from '../../../../../services/http';
import { useApiGet } from '../../../../../hooks/useApiGet';
import { percent } from '../../../../../utils/format';
import { useRunner } from '../../../../../hooks/useRunner';
import type {
  ImportError, ImportResponse, ImportRow, ParallelRunProps, Result, Run, RunDetail, RunStatus, StoreOption, Tolerance,
} from './ParallelRun.Types';

/* SCR-114 Diagnostics · Parallel run (F-B16, REQ-083, CALC-051). Compares the compat P&L with
   exports finance downloads by hand from the other tool; no vendor API is used. The API does every
   comparison; amounts arrive as 4-dp strings and render through <Money>, null as "—", never 0.
   Sign-off needs a second person (SECOND_PERSON_REQUIRED from the API is shown as returned). */
const MODES: Record<string, string> = { mirror: "Mirror the reference tool's settings", as_configured: 'As configured' };
const STATUS_TONE: Record<RunStatus, 'neutral' | 'info' | 'success' | 'danger'> = {
  planned: 'neutral', running: 'info', passed: 'success', failed: 'danger', aborted: 'neutral' };
const KINDS: [string, string][] = [['dashboard_by_day', 'Dashboard by day'], ['dashboard_by_month', 'Dashboard by month']];
const GRAINS: [string, string][] = [['month', 'Month'], ['day', 'Day']];
const FILTERS: [string, string][] = [['all', 'All'], ['out', 'Out of tolerance'], ['unexplained', 'Unexplained']];
const METRICS: Record<string, string> = { orders: 'Orders', units: 'Units', sales: 'Sales', advertising: 'Advertising cost',
  shipping_costs: 'Shipping costs', pick_pack: 'Pick & pack', payment_fees: 'Payment fees', cogs: 'Cost of goods', tax: 'Tax',
  gross_profit: 'Gross profit', expenses: 'Expenses', net_profit: 'Net profit' };
const REASONS: [string, string][] = [['known_config_gap', 'Known configuration difference'], ['timing_lag', 'Timing (refund date / settlement lag)'],
  ['fx_presentation', 'FX presentation'], ['data_fix', 'Data fixed'], ['vendor_defect', 'Defect in the reference tool'], ['other', 'Other']];
const COUNTS = new Set(['orders', 'units']);
const CONFLICT = 'Something changed on the server first. The latest values were reloaded — check them and try again.';
const metric = (m: string) => METRICS[m] ?? m.replaceAll('_', ' ');
const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const options = (list: [string, string][]) => list.map(([v, l]) => <option key={v} value={v}>{l}</option>);

/** A count prints as a whole number, an amount through <Money>; null is an explicit dash. */
function Value({ v, code, currency }: { v: string | null; code: string; currency: string }) {
  if (v === null) return <>—</>;
  return COUNTS.has(code) ? <>{new Decimal(v).toFixed(0)}</> : <Money value={v} currency={currency} />;
}

const problemColumns: DataColumn<ImportError>[] = [
  { key: 'row', header: 'Row', rowHeader: true, cell: x => x.row },
  { key: 'field', header: 'Field', cell: x => x.field },
  { key: 'problem', header: 'Problem', cell: x => x.message },
];

export function ParallelRun(p: ParallelRunProps) {
  const granted = (code: string) => p.grants.some(g => ['*', code].includes(g.function_code) && g.product_scope === '*');
  const canRead = p.grants.some(g => ['*', 'profit.read'].includes(g.function_code));
  const canWrite = granted('costing.write');
  const off = p.preview || !p.workspace || !canRead;
  const runs = useApiGet<{ items: Run[] }>(off ? null : '/parallel-runs', p.workspace, p.onSessionExpired);
  const [picked, setPicked] = useState('');
  const id = picked || runs.data?.items[0]?.id || '';
  const detail = useApiGet<RunDetail>(off || !id ? null : `/parallel-runs/${id}`, p.workspace, p.onSessionExpired);
  const [grain, setGrain] = useState('month');
  const [filter, setFilter] = useState('all');
  const results = useApiGet<{ currency: string; items: Result[] }>(off || !id ? null
    : `/parallel-runs/${id}/results?grain=${grain}&status=${filter}`, p.workspace, p.onSessionExpired);
  const stores = useApiGet<{ stores: StoreOption[] }>(off || !canWrite ? null : '/stores', p.workspace, p.onSessionExpired);
  const tolerances = useApiGet<{ items: Tolerance[] }>(off ? null : '/parallel-run-tolerances', p.workspace, p.onSessionExpired);
  const refresh = () => { runs.retry(); detail.retry(); results.retry(); tolerances.retry(); };
  const { busy, error, run } = useRunner(p.onSessionExpired, refresh);
  const [notice, setNotice] = useState('');
  const [draft, setDraft] = useState({ store_id: '', name: '', starts_on: '', ends_on: '', settings_profile: 'mirror' });
  const [file, setFile] = useState({ name: 'reference-export.csv', content: '', kind: 'dashboard_by_month' });
  const [validated, setValidated] = useState('');
  const [upload, setUpload] = useState<(ImportResponse & { validateOnly: boolean }) | null>(null);
  const [explaining, setExplaining] = useState('');
  const [why, setWhy] = useState({ explained_by: '', explanation: '' });
  const [editing, setEditing] = useState('');
  const [tol, setTol] = useState({ abs: '', pct: '' });
  const [showTolerances, setShowTolerances] = useState(false);

  if (p.preview) return <Panel title="Parallel run"><EmptyState title="Preview shows the layout only"
    detail="Sign in to compare parallel-run exports." /></Panel>;
  if (!canRead) return <EmptyState title="Profit access not assigned" detail="The parallel run needs profit.read permission. Ask your administrator for access." />;

  async function call<T>(method: 'POST' | 'PUT' | 'PATCH', path: string, body?: unknown): Promise<T> {
    setNotice('');
    try { return await send<T>(method, path, p.workspace, p.csrf, body); }
    catch (err) {
      if (err instanceof ApiError && err.status === 409) { refresh(); throw new Error(CONFLICT); }
      throw err;
    }
  }
  const key = `${file.kind}\n${file.content}`;
  const sendFile = (validateOnly: boolean) => void run(async () => {
    const r = await call<ImportResponse>('POST', `/parallel-runs/${id}/imports`,
      { file_name: file.name, export_kind: file.kind, content: file.content, validate_only: validateOnly });
    setUpload({ ...r, validateOnly });
    setValidated(validateOnly && !r.import.errors.length ? key : '');
  });
  function create(e: FormEvent) {
    e.preventDefault();
    void run(async () => { const r = await call<Run>('POST', '/parallel-runs', draft); setPicked(r.id); setNotice(`Parallel run "${r.name}" created.`); });
  }
  function explain(r: Result, e: FormEvent) {
    e.preventDefault();
    void run(() => call('PATCH', `/parallel-runs/${id}/results/${r.id}`, why)).then(ok => { if (ok) setExplaining(''); });
  }
  function saveTolerance(t: Tolerance, e: FormEvent) {
    e.preventDefault();
    void run(() => call('PUT', '/parallel-run-tolerances', { metric_code: t.metric_code, grain: t.grain,
      abs_tolerance: new Decimal(tol.abs).toFixed(4), pct_tolerance: new Decimal(tol.pct).toFixed(6), currency: t.currency }))
      .then(ok => { if (ok) setEditing(''); });
  }

  const list = runs.data?.items ?? [];
  const d = detail.data?.id === id ? detail.data : undefined;
  const items = results.data?.items ?? [];
  const currency = results.data?.currency ?? d?.currency ?? '';

  const runColumns: DataColumn<Run>[] = [
    { key: 'run', header: 'Run', rowHeader: true, cell: r => <>{r.name}{r.id === id && <span className="sr-only">, open</span>}
      <Text size="xs" tone="muted" block>{r.store_name}</Text></> },
    { key: 'dates', header: 'Dates', cell: r => `${r.starts_on} – ${r.ends_on}` },
    { key: 'mode', header: 'Mode', cell: r => MODES[r.settings_profile] },
    { key: 'status', header: 'Status', cell: r => <Badge tone={STATUS_TONE[r.status]} label={title(r.status)} /> },
    { key: 'out', header: 'Out of tolerance', align: 'right', cell: r => r.summary.out_of_tolerance },
    { key: 'unexplained', header: 'Unexplained', align: 'right', cell: r => r.summary.unexplained },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: r => <Button variant="secondary"
      disabled={r.id === id} aria-label={`Open ${r.name}`}
      onClick={() => { setPicked(r.id); setUpload(null); setExplaining(''); }}>Open</Button> },
  ];
  const importColumns: DataColumn<ImportRow>[] = [
    { key: 'file', header: 'File', rowHeader: true, cell: i => i.file_name },
    { key: 'kind', header: 'Kind', cell: i => KINDS.find(([k]) => k === i.export_kind)?.[1] ?? i.export_kind },
    { key: 'period', header: 'Period', cell: i => `${i.period_from} – ${i.period_to}` },
    { key: 'rows', header: 'Rows', align: 'right', cell: i => i.row_count },
    { key: 'status', header: 'Status', cell: i => <Badge tone={i.status === 'parsed' ? 'success' : 'danger'} label={title(i.status)} /> },
    { key: 'imported', header: 'Imported (UTC)', cell: i => <When value={i.imported_at} tz="UTC" /> },
  ];
  const explanation = (r: Result) => {
    if (explaining === r.id) {
      return <form aria-label={`Explain ${metric(r.metric_code)} ${r.grain_key}`} onSubmit={e => explain(r, e)}
        className="flex min-w-64 flex-col gap-3">
        <Field label="Reason">{f => <Select {...f} required value={why.explained_by}
          onChange={e => setWhy({ ...why, explained_by: e.target.value })}>
          <option value="">Choose…</option>{options(REASONS)}</Select>}</Field>
        <Field label="Explanation">{f => <Textarea {...f} required minLength={1} maxLength={500} rows={2}
          value={why.explanation} onChange={e => setWhy({ ...why, explanation: e.target.value })} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={busy || !why.explained_by || !why.explanation.trim()}>Save explanation</Button>
          <Button variant="secondary" onClick={() => setExplaining('')}>Cancel</Button>
        </div>
      </form>;
    }
    if (r.explained_by) {
      return <>{REASONS.find(([k]) => k === r.explained_by)?.[1] ?? r.explained_by}
        {r.explanation && <Text size="xs" block>{r.explanation}</Text>}
        {r.reviewed_by_email && <Text size="xs" tone="muted" block>{r.reviewed_by_email} · <When value={r.reviewed_at} tz="UTC" /></Text>}</>;
    }
    return !r.within_tolerance && canWrite ? <Button variant="secondary" aria-label={`Explain ${metric(r.metric_code)} ${r.grain_key}`}
      onClick={() => { setExplaining(r.id); setWhy({ explained_by: '', explanation: '' }); }}>Explain</Button> : '—';
  };
  const resultColumns: DataColumn<Result>[] = [
    { key: 'period', header: 'Period', rowHeader: true, cell: r => r.grain_key },
    { key: 'line', header: 'Line', cell: r => metric(r.metric_code) },
    { key: 'ours', header: 'Ours', align: 'right', cell: r => <Value v={r.ours} code={r.metric_code} currency={currency} /> },
    { key: 'theirs', header: 'Reference', align: 'right', cell: r => <Value v={r.theirs} code={r.metric_code} currency={currency} /> },
    { key: 'diff', header: 'Δ', align: 'right', cell: r => <Value v={r.diff} code={r.metric_code} currency={currency} /> },
    { key: 'pct', header: 'Δ %', align: 'right', cell: r => percent(r.diff_pct, 2) },
    { key: 'status', header: 'Status', cell: r => (r.within_tolerance ? <Badge tone="success" label="Within tolerance" />
      : <Badge tone="warning" label="Out of tolerance" />) },
    { key: 'explanation', header: 'Explanation', cell: explanation },
  ];
  const toleranceColumns: DataColumn<Tolerance>[] = [
    { key: 'line', header: 'Line', rowHeader: true, cell: t => metric(t.metric_code) },
    { key: 'grain', header: 'Grain', cell: t => title(t.grain) },
    { key: 'abs', header: 'Absolute', align: 'right', cell: t => (t.currency ? <Money value={t.abs_tolerance} currency={t.currency} />
      : new Decimal(t.abs_tolerance).toFixed(0)) },
    { key: 'pct', header: '%', align: 'right', cell: t => percent(t.pct_tolerance, 2) },
    { key: 'source', header: 'Source', cell: t => (t.source === 'default' ? 'Default (proposed)' : 'Workspace') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: t => {
      const k = `${t.metric_code}:${t.grain}`;
      if (editing === k) {
        return <form aria-label={`Tolerance for ${metric(t.metric_code)} by ${t.grain}`} onSubmit={e => saveTolerance(t, e)}
          className="flex min-w-64 flex-col gap-3">
          <Field label={`Absolute${t.currency ? ` (${t.currency})` : ''}`}>{f => <Input {...f} required inputMode="decimal"
            pattern="^\d{1,14}(\.\d{1,4})?$" value={tol.abs} onChange={e => setTol({ ...tol, abs: e.target.value.trim() })} />}</Field>
          <Field label="Percentage as a ratio (0.005 = 0.5 %)">{f => <Input {...f} required inputMode="decimal"
            pattern="^[01](\.\d{1,6})?$" value={tol.pct} onChange={e => setTol({ ...tol, pct: e.target.value.trim() })} />}</Field>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy}>Save tolerance</Button>
            <Button variant="secondary" onClick={() => setEditing('')}>Cancel</Button>
          </div>
        </form>;
      }
      return canWrite && <Button variant="secondary" aria-label={`Edit tolerance for ${metric(t.metric_code)} by ${t.grain}`}
        onClick={() => { setEditing(k); setTol({ abs: t.abs_tolerance, pct: t.pct_tolerance }); }}>Edit</Button>;
    } },
  ];

  return <div className="flex flex-col gap-4">
    <Notice>Compares this app's compat P&L with exports from the tool being replaced, uploaded by finance during the two-month
      parallel run. Nothing is read from that tool's API.</Notice>
    {(error || runs.error) && <ErrorState message={error || runs.error!} retry={runs.error ? runs.retry : undefined} />}
    {notice && <Notice tone="success">{notice}</Notice>}

    <Panel title="Parallel runs" flush>
      <DataTable caption="Parallel runs" columns={runColumns} rows={list} rowKey={r => r.id} loading={runs.loading && !runs.data}
        empty={{ title: 'No parallel runs yet',
          detail: 'Create a run for a store, then upload the dashboard exports finance downloads each month.' }} />
    </Panel>
    {canWrite && <Panel title="New parallel run" onSubmit={create} footer="Mirror mode copies the other tool's settings to test
      arithmetic parity; As configured shows the intended differences, and each one must be explained.">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Store">{f => <Select {...f} required value={draft.store_id} onChange={e => setDraft({ ...draft, store_id: e.target.value })}>
          <option value="">Choose…</option>{(stores.data?.stores ?? []).filter(s => s.active && s.channel !== 'b2b')
            .map(s => <option key={s.id} value={s.id}>{s.name} · {s.currency}</option>)}</Select>}</Field>
        <Field label="Name">{f => <Input {...f} required maxLength={120} value={draft.name}
          onChange={e => setDraft({ ...draft, name: e.target.value })} />}</Field>
        <Field label="Mode">{f => <Select {...f} value={draft.settings_profile}
          onChange={e => setDraft({ ...draft, settings_profile: e.target.value })}>
          {Object.entries(MODES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
        <Field label="Starts on">{f => <Input {...f} type="date" required value={draft.starts_on}
          onChange={e => setDraft({ ...draft, starts_on: e.target.value })} />}</Field>
        <Field label="Ends on">{f => <Input {...f} type="date" required min={draft.starts_on || undefined} value={draft.ends_on}
          onChange={e => setDraft({ ...draft, ends_on: e.target.value })} />}</Field>
        <div className="flex items-end">
          <Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Create run</Button>
        </div>
      </div>
    </Panel>}

    {detail.error && <ErrorState message={detail.error} retry={detail.retry} />}
    {d && <>
      <Panel title={d.name} actions={<Badge tone={STATUS_TONE[d.status]} label={title(d.status)} />}>
        <div className="flex flex-col gap-3">
          <Text as="p" size="xs">{d.store_name} · {d.currency} · {d.starts_on} – {d.ends_on} · {MODES[d.settings_profile]} · created by {d.created_by_email}</Text>
          <h3 className="m-0"><Text weight="medium">Exit criteria</Text></h3>
          {d.exit_criteria.months.length > 0 && <Text as="p" size="xs" tone="muted">Closed months compared: {d.exit_criteria.months.join(', ')}</Text>}
          <ul aria-label="Exit criteria" className="m-0 flex list-none flex-col gap-2 p-0">{d.exit_criteria.checks.map(c => <li key={c.code}
            className="flex items-start gap-2">
            <Text tone={c.passed ? 'success' : 'muted'}>{c.passed ? <CheckCircle2 size={16} aria-hidden="true" />
              : <CircleDashed size={16} aria-hidden="true" />}</Text>
            <div className="flex flex-col"><Text><Text weight="medium">{c.passed ? 'Met' : 'Not met'}:</Text> {c.label}</Text>
              <Text size="xs" tone="muted">{c.detail}</Text></div></li>)}</ul>
          {d.signed_off_by_email
            ? <Text as="p" size="xs">Signed off by {d.signed_off_by_email} on <When value={d.signed_off_at} tz="UTC" /> (UTC).</Text>
            : canWrite && <div className="flex flex-wrap items-center gap-3">
              <Button disabled={busy || !d.exit_criteria.met}
                onClick={() => void run(async () => { await call('POST', `/parallel-runs/${id}/sign-off`, { revision: d.revision });
                  setNotice('Parallel run signed off.'); })}>Sign off</Button>
              {!d.exit_criteria.met && <Text size="xs" tone="muted">Sign-off opens when every exit criterion is met</Text>}</div>}
        </div>
      </Panel>

      <Panel title="Uploaded exports" flush actions={canWrite && <Button variant="secondary" disabled={busy}
        icon={<RefreshCw size={16} aria-hidden="true" />}
        onClick={() => void run(async () => { const r = await call<{ results: number }>('POST', `/parallel-runs/${id}/compare`);
          setNotice(`Comparison re-run: ${r.results} values compared.`); })}>Re-run comparison</Button>}>
        <DataTable caption="Uploaded exports" columns={importColumns} rows={d.imports} rowKey={i => i.id ?? i.file_name}
          empty={{ title: 'No exports uploaded', detail: 'Upload a dashboard export below.' }} />
        {(canWrite || upload) && <div className="flex flex-col gap-4 p-4 sm:p-5">
          {canWrite && <>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Export kind">{f => <Select {...f} value={file.kind}
                onChange={e => { setFile({ ...file, kind: e.target.value }); setUpload(null); }}>{options(KINDS)}</Select>}</Field>
              <Field label="CSV file">{f => <Input {...f} type="file" accept=".csv,text/csv"
                onChange={e => { const x = e.target.files?.[0]; if (x) void x.text().then(content => { setFile({ ...file, name: x.name, content }); setUpload(null); }); }} />}</Field>
              <Field label="CSV content" className="sm:col-span-2" hint="Validation writes nothing. Import is enabled once this exact
                file has validated with no problems; the same file is never imported twice.">{f => <Textarea {...f} mono rows={5}
                value={file.content} onChange={e => { setFile({ ...file, content: e.target.value }); setUpload(null); }} />}</Field>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" disabled={busy || !file.content} onClick={() => sendFile(true)}>Validate</Button>
              <Button disabled={busy || validated !== key} icon={<Upload size={16} aria-hidden="true" />}
                onClick={() => sendFile(false)}>Import and compare</Button>
            </div>
          </>}
          {upload && <div role="status" aria-label="Upload result" className="flex flex-col gap-3">
            <Text as="p" weight="medium">{upload.already_applied ? 'This file was imported earlier'
              : upload.validateOnly ? `${upload.import.row_count} rows · ${upload.import.errors.length} problems`
                : `${upload.import.row_count} rows imported · ${upload.compared} values compared`}</Text>
            {upload.import.errors.length > 0 && <DataTable caption="Problems" columns={problemColumns} rows={upload.import.errors}
              rowKey={x => `${x.row}:${x.field}:${x.code}`} />}
            {upload.import.ignored_columns.length > 0 && <Notice tone="warning">Columns not recognised: {upload.import.ignored_columns.join(', ')};
              exact export headers of the reference tool are not verified yet.</Notice>}
          </div>}
        </div>}
      </Panel>

      <Panel title="Comparison" flush footer="Within tolerance means |ours − reference| ≤ max(absolute, % × |reference|). A missing
        value shows —, never 0." actions={<>
          <Field label="Grain">{f => <Select {...f} value={grain} onChange={e => setGrain(e.target.value)}>{options(GRAINS)}</Select>}</Field>
          <Field label="Rows">{f => <Select {...f} value={filter} onChange={e => setFilter(e.target.value)}>{options(FILTERS)}</Select>}</Field></>}>
        {results.error && <div className="px-4 pb-4 sm:px-5"><ErrorState message={results.error} retry={results.retry} /></div>}
        <DataTable caption="Our compat P&L against the uploaded export" columns={resultColumns} rows={items} rowKey={r => r.id}
          loading={results.loading && !results.data} empty={{ title: 'No comparison rows',
            detail: 'Upload an export or change the filters. Rows appear once both sides have values for a period.' }} />
      </Panel>
    </>}

    <Panel title="Tolerances" flush actions={<Button variant="secondary" aria-expanded={showTolerances}
      onClick={() => setShowTolerances(!showTolerances)}>{showTolerances ? 'Hide' : 'Show'}</Button>}
      description="Within tolerance means |ours − reference| ≤ max(absolute, % × |reference|). The default tolerances are PROPOSED.
        A changed tolerance applies from the next comparison.">
      {showTolerances && <>
        {tolerances.error && <div className="px-4 pb-4 sm:px-5"><ErrorState message={tolerances.error} retry={tolerances.retry} /></div>}
        <DataTable caption="Tolerances per line and grain" columns={toleranceColumns} rows={tolerances.data?.items ?? []}
          rowKey={t => `${t.metric_code}:${t.grain}`} loading={tolerances.loading && !tolerances.data} />
      </>}
    </Panel>
  </div>;
}
