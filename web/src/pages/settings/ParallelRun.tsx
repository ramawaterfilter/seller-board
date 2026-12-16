import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { CheckCircle2, CircleDashed, Plus, RefreshCw, Upload } from 'lucide-react';
import { ApiError, type Grant } from '../../api';
import { EmptyState, ErrorState, Money, StatusBadge, When } from '../../components/ui';
import { send } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { percent } from '../../utils/format';
import { useRunner } from '../../hooks/useRunner';

/* SCR-114 Diagnostics · Parallel run (F-B16, REQ-083, CALC-051). Compares the compat P&L with
   exports finance downloads by hand from the other tool; no vendor API is used. The API does every
   comparison; amounts arrive as 4-dp strings and render through <Money>, null as "—", never 0. */
interface Props { workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void }

type RunStatus = 'planned' | 'running' | 'passed' | 'failed' | 'aborted';
interface Run { id: string; store_id: string; store_name: string; currency: string; name: string; starts_on: string; ends_on: string;
  settings_profile: 'mirror' | 'as_configured'; status: RunStatus; created_by_email: string;
  signed_off_by_email: string | null; signed_off_at: string | null; revision: number;
  summary: { imports: number; results: number; within: number; out_of_tolerance: number; unexplained: number } }
interface ImportRow { id: string | null; file_name: string; export_kind: string; period_from: string; period_to: string; row_count: number;
  status: 'parsed' | 'rejected'; errors: { row: number; field: string; code: string; message: string }[]; ignored_columns: string[]; imported_at: string }
interface RunDetail extends Run { exit_criteria: { met: boolean; months: string[]; checks: { code: string; label: string; passed: boolean; detail: string }[] };
  imports: ImportRow[] }
interface ImportResponse { import: ImportRow; already_applied: boolean; compared: number }
interface Result { id: string; grain: string; grain_key: string; metric_code: string; ours: string | null; theirs: string | null;
  diff: string | null; diff_pct: string | null; within_tolerance: boolean; explained_by: string | null; explanation: string | null;
  reviewed_by_email: string | null; reviewed_at: string | null }
interface Tolerance { metric_code: string; grain: string; abs_tolerance: string; pct_tolerance: string; currency: string | null; source: 'default' | 'workspace' }
interface StoreOption { id: string; name: string; currency: string; channel: string; active: boolean }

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

/** A count prints as a whole number, an amount through <Money>; null is an explicit dash. */
function Value({ v, code, currency }: { v: string | null; code: string; currency: string }) {
  if (v === null) return <>—</>;
  return COUNTS.has(code) ? <>{new Decimal(v).toFixed(0)}</> : <Money value={v} currency={currency} />;
}

export function ParallelRun(p: Props) {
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

  if (p.preview) return <section className="panel"><EmptyState title="Preview shows the layout only" detail="Sign in to compare parallel-run exports." /></section>;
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
  return <>
    <p className="info-note">Compares this app's compat P&L with exports from the tool being replaced, uploaded by finance during the two-month parallel run.
      Nothing is read from that tool's API.</p>
    {(error || runs.error) && <ErrorState message={error || runs.error!} retry={runs.error ? runs.retry : undefined} />}
    {notice && <p role="status" className="tiny">{notice}</p>}

    <section className="panel data-table" aria-label="Parallel runs">
      <div className="table-toolbar"><h2 className="panel-title">Parallel runs</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Parallel runs</caption>
        <thead><tr><th scope="col">Run</th><th scope="col">Dates</th><th scope="col">Mode</th><th scope="col">Status</th>
          <th scope="col" className="numeric">Out of tolerance</th><th scope="col" className="numeric">Unexplained</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{list.map(r => <tr key={r.id} aria-current={r.id === id ? 'true' : undefined}>
          <th scope="row">{r.name}<span className="tiny muted block">{r.store_name}</span></th>
          <td>{r.starts_on} – {r.ends_on}</td><td>{MODES[r.settings_profile]}</td>
          <td><StatusBadge tone={STATUS_TONE[r.status]} label={title(r.status)} /></td>
          <td className="numeric">{r.summary.out_of_tolerance}</td><td className="numeric">{r.summary.unexplained}</td>
          <td><button type="button" className="secondary-button" disabled={r.id === id} aria-label={`Open ${r.name}`}
            onClick={() => { setPicked(r.id); setUpload(null); setExplaining(''); }}>Open</button></td></tr>)}
          {!runs.loading && !list.length && <tr><td colSpan={7}><EmptyState title="No parallel runs yet"
            detail="Create a run for a store, then upload the dashboard exports finance downloads each month." /></td></tr>}
        </tbody></table></div>
      {canWrite && <form className="batch-form" aria-label="New parallel run" onSubmit={create}>
        <h3 className="panel-title">New parallel run</h3>
        <label className="topbar-field"><span>Store</span><select required value={draft.store_id} onChange={e => setDraft({ ...draft, store_id: e.target.value })}>
          <option value="">Choose…</option>{(stores.data?.stores ?? []).filter(s => s.active && s.channel !== 'b2b')
            .map(s => <option key={s.id} value={s.id}>{s.name} · {s.currency}</option>)}</select></label>
        <label className="topbar-field"><span>Name</span><input required maxLength={120} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
        <label className="topbar-field"><span>Starts on</span><input type="date" required value={draft.starts_on} onChange={e => setDraft({ ...draft, starts_on: e.target.value })} /></label>
        <label className="topbar-field"><span>Ends on</span><input type="date" required min={draft.starts_on || undefined} value={draft.ends_on}
          onChange={e => setDraft({ ...draft, ends_on: e.target.value })} /></label>
        <label className="topbar-field"><span>Mode</span><select value={draft.settings_profile} onChange={e => setDraft({ ...draft, settings_profile: e.target.value })}>
          {Object.entries(MODES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Create run</button>
        <p className="tiny muted">Mirror mode copies the other tool's settings to test arithmetic parity; As configured shows the intended
          differences, and each one must be explained.</p>
      </form>}
    </section>

    {detail.error && <ErrorState message={detail.error} retry={detail.retry} />}
    {d && <>
      <section className="panel" aria-label="Selected run">
        <div className="table-toolbar"><h2 className="panel-title">{d.name}</h2>
          <StatusBadge tone={STATUS_TONE[d.status]} label={title(d.status)} /></div>
        <p className="tiny">{d.store_name} · {d.currency} · {d.starts_on} – {d.ends_on} · {MODES[d.settings_profile]} · created by {d.created_by_email}</p>
        <h3 className="panel-title">Exit criteria</h3>
        {d.exit_criteria.months.length > 0 && <p className="tiny muted">Closed months compared: {d.exit_criteria.months.join(', ')}</p>}
        <ul aria-label="Exit criteria">{d.exit_criteria.checks.map(c => <li key={c.code}>
          {c.passed ? <CheckCircle2 size={16} aria-hidden="true" /> : <CircleDashed size={16} aria-hidden="true" />}
          <strong> {c.passed ? 'Met' : 'Not met'}:</strong> {c.label} <span className="tiny muted block">{c.detail}</span></li>)}</ul>
        {d.signed_off_by_email
          ? <p className="tiny">Signed off by {d.signed_off_by_email} on <When value={d.signed_off_at} tz="UTC" /> (UTC).</p>
          : canWrite && <div className="inline-actions">
            <button type="button" className="primary-button" disabled={busy || !d.exit_criteria.met}
              onClick={() => void run(async () => { await call('POST', `/parallel-runs/${id}/sign-off`, { revision: d.revision });
                setNotice('Parallel run signed off.'); })}>Sign off</button>
            {!d.exit_criteria.met && <span className="tiny muted">Sign-off opens when every exit criterion is met.</span>}</div>}
      </section>

      <section className="panel data-table" aria-label="Imports">
        <div className="table-toolbar"><h2 className="panel-title">Uploaded exports</h2>
          {canWrite && <button type="button" className="secondary-button" disabled={busy}
            onClick={() => void run(async () => { const r = await call<{ results: number }>('POST', `/parallel-runs/${id}/compare`);
              setNotice(`Comparison re-run: ${r.results} values compared.`); })}><RefreshCw size={16} aria-hidden="true" />Re-run comparison</button>}</div>
        <div className="table-scroll"><table><caption className="sr-only">Uploaded exports</caption>
          <thead><tr><th scope="col">File</th><th scope="col">Kind</th><th scope="col">Period</th><th scope="col" className="numeric">Rows</th>
            <th scope="col">Status</th><th scope="col">Imported (UTC)</th></tr></thead>
          <tbody>{d.imports.map(i => <tr key={i.id ?? i.file_name}><th scope="row">{i.file_name}</th>
            <td>{KINDS.find(([k]) => k === i.export_kind)?.[1] ?? i.export_kind}</td><td>{i.period_from} – {i.period_to}</td>
            <td className="numeric">{i.row_count}</td>
            <td><StatusBadge tone={i.status === 'parsed' ? 'success' : 'danger'} label={title(i.status)} /></td>
            <td className="tiny"><When value={i.imported_at} tz="UTC" /></td></tr>)}
            {!d.imports.length && <tr><td colSpan={6}><EmptyState title="No exports uploaded" detail="Upload a dashboard export below." /></td></tr>}
          </tbody></table></div>
        {canWrite && <div className="batch-form">
          <label className="topbar-field"><span>Export kind</span><select value={file.kind} onChange={e => { setFile({ ...file, kind: e.target.value }); setUpload(null); }}>
            {KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label className="topbar-field wide-field"><span>CSV file</span><input type="file" accept=".csv,text/csv"
            onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ ...file, name: f.name, content }); setUpload(null); }); }} /></label>
          <label className="topbar-field wide-field"><span>CSV content</span><textarea rows={5} value={file.content}
            onChange={e => { setFile({ ...file, content: e.target.value }); setUpload(null); }} /></label>
          <button type="button" className="secondary-button" disabled={busy || !file.content} onClick={() => sendFile(true)}>Validate</button>
          <button type="button" className="primary-button" disabled={busy || validated !== key} onClick={() => sendFile(false)}>
            <Upload size={16} aria-hidden="true" />Import and compare</button>
          <p className="tiny muted">Validation writes nothing. Import is enabled once this exact file has validated with no problems; the same file is never imported twice.</p>
        </div>}
        {upload && <div role="status" aria-label="Upload result">
          <h3 className="panel-title">{upload.already_applied ? 'This file was imported earlier'
            : upload.validateOnly ? `${upload.import.row_count} rows · ${upload.import.errors.length} problems`
              : `${upload.import.row_count} rows imported · ${upload.compared} values compared`}</h3>
          {upload.import.errors.length > 0 && <div className="table-scroll"><table><caption className="sr-only">Problems</caption>
            <thead><tr><th scope="col">Row</th><th scope="col">Field</th><th scope="col">Problem</th></tr></thead>
            <tbody>{upload.import.errors.map((x, i) => <tr key={i}><th scope="row">{x.row}</th><td>{x.field}</td><td>{x.message}</td></tr>)}</tbody></table></div>}
          {upload.import.ignored_columns.length > 0 && <p className="info-note">Columns not recognised: {upload.import.ignored_columns.join(', ')};
            exact export headers of the reference tool are not verified yet.</p>}
        </div>}
      </section>

      <section className="panel data-table" aria-label="Comparison results">
        <div className="table-toolbar"><h2 className="panel-title">Comparison</h2>
          <div className="inline-actions">
            <label className="topbar-field"><span>Grain</span><select value={grain} onChange={e => setGrain(e.target.value)}>
              {GRAINS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            <label className="topbar-field"><span>Rows</span><select value={filter} onChange={e => setFilter(e.target.value)}>
              {FILTERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></div></div>
        {results.error && <ErrorState message={results.error} retry={results.retry} />}
        <div className="table-scroll"><table><caption className="sr-only">Our compat P&L against the uploaded export</caption>
          <thead><tr><th scope="col">Period</th><th scope="col">Line</th><th scope="col" className="numeric">Ours</th>
            <th scope="col" className="numeric">Reference</th><th scope="col" className="numeric">Δ</th><th scope="col" className="numeric">Δ %</th>
            <th scope="col">Status</th><th scope="col">Explanation</th></tr></thead>
          <tbody>{items.map(r => [
            <tr key={r.id}><th scope="row">{r.grain_key}</th><td>{metric(r.metric_code)}</td>
              <td className="numeric"><Value v={r.ours} code={r.metric_code} currency={currency} /></td>
              <td className="numeric"><Value v={r.theirs} code={r.metric_code} currency={currency} /></td>
              <td className="numeric"><Value v={r.diff} code={r.metric_code} currency={currency} /></td>
              <td className="numeric">{percent(r.diff_pct, 2)}</td>
              <td>{r.within_tolerance ? <StatusBadge tone="success" label="Within tolerance" /> : <StatusBadge tone="warning" label="Out of tolerance" />}</td>
              <td>{r.explained_by ? <>{REASONS.find(([k]) => k === r.explained_by)?.[1] ?? r.explained_by}
                {r.explanation && <span className="tiny block">{r.explanation}</span>}
                {r.reviewed_by_email && <span className="tiny muted block">{r.reviewed_by_email} · <When value={r.reviewed_at} tz="UTC" /></span>}</>
                : !r.within_tolerance && canWrite ? <button type="button" className="secondary-button"
                  aria-label={`Explain ${metric(r.metric_code)} ${r.grain_key}`}
                  onClick={() => { setExplaining(r.id); setWhy({ explained_by: '', explanation: '' }); }}>Explain</button> : '—'}</td></tr>,
            explaining === r.id && <tr key={`${r.id}-explain`}><td colSpan={8}>
              <form className="batch-form" aria-label={`Explain ${metric(r.metric_code)} ${r.grain_key}`} onSubmit={e => explain(r, e)}>
                <label className="topbar-field"><span>Reason</span><select required value={why.explained_by} onChange={e => setWhy({ ...why, explained_by: e.target.value })}>
                  <option value="">Choose…</option>{REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
                <label className="topbar-field wide-field"><span>Explanation</span><textarea required minLength={1} maxLength={500} rows={2}
                  value={why.explanation} onChange={e => setWhy({ ...why, explanation: e.target.value })} /></label>
                <button type="submit" className="primary-button" disabled={busy || !why.explained_by || !why.explanation.trim()}>Save explanation</button>
                <button type="button" className="secondary-button" onClick={() => setExplaining('')}>Cancel</button>
              </form></td></tr>,
          ])}
            {!results.loading && !results.error && !items.length && <tr><td colSpan={8}><EmptyState title="No comparison rows"
              detail="Upload an export or change the filters. Rows appear once both sides have values for a period." /></td></tr>}
          </tbody></table></div>
        <div className="table-footer"><span>Within tolerance means |ours − reference| ≤ max(absolute, % × |reference|). A missing value shows —, never 0.</span></div>
      </section>
    </>}

    <details className="panel">
      <summary className="secondary-button">Tolerances</summary>
      <p className="tiny muted">Within tolerance means |ours − reference| ≤ max(absolute, % × |reference|). The default tolerances are PROPOSED.
        A changed tolerance applies from the next comparison.</p>
      {tolerances.error && <ErrorState message={tolerances.error} retry={tolerances.retry} />}
      <div className="table-scroll"><table><caption className="sr-only">Tolerances per line and grain</caption>
        <thead><tr><th scope="col">Line</th><th scope="col">Grain</th><th scope="col" className="numeric">Absolute</th>
          <th scope="col" className="numeric">%</th><th scope="col">Source</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(tolerances.data?.items ?? []).map(t => { const k = `${t.metric_code}:${t.grain}`; return [
          <tr key={k}><th scope="row">{metric(t.metric_code)}</th><td>{title(t.grain)}</td>
            <td className="numeric">{t.currency ? <Money value={t.abs_tolerance} currency={t.currency} /> : new Decimal(t.abs_tolerance).toFixed(0)}</td>
            <td className="numeric">{percent(t.pct_tolerance, 2)}</td>
            <td>{t.source === 'default' ? 'Default (proposed)' : 'Workspace'}</td>
            <td>{canWrite && <button type="button" className="secondary-button" aria-label={`Edit tolerance for ${metric(t.metric_code)} by ${t.grain}`}
              onClick={() => { setEditing(k); setTol({ abs: t.abs_tolerance, pct: t.pct_tolerance }); }}>Edit</button>}</td></tr>,
          editing === k && <tr key={`${k}-edit`}><td colSpan={6}>
            <form className="batch-form" aria-label={`Tolerance for ${metric(t.metric_code)} by ${t.grain}`} onSubmit={e => saveTolerance(t, e)}>
              <label className="topbar-field"><span>Absolute{t.currency ? ` (${t.currency})` : ''}</span><input required inputMode="decimal"
                pattern="^\d{1,14}(\.\d{1,4})?$" value={tol.abs} onChange={e => setTol({ ...tol, abs: e.target.value.trim() })} /></label>
              <label className="topbar-field"><span>Percentage as a ratio (0.005 = 0.5 %)</span><input required inputMode="decimal"
                pattern="^[01](\.\d{1,6})?$" value={tol.pct} onChange={e => setTol({ ...tol, pct: e.target.value.trim() })} /></label>
              <button type="submit" className="primary-button" disabled={busy}>Save tolerance</button>
              <button type="button" className="secondary-button" onClick={() => setEditing('')}>Cancel</button>
            </form></td></tr>]; })}</tbody></table></div>
    </details>
  </>;
}
