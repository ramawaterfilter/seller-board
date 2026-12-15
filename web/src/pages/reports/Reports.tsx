import { useState, type FormEvent } from 'react';
import { Download, Link2, Plus, TriangleAlert } from 'lucide-react';
import { ApiError, api } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { When } from '../../components/ui/When';
import { send } from '../../costsApi';
import { profitPath, useApiGet, type MoneyValue } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { MoneyText } from '../profit/format';

/* Reports & finance (WP-11 / WP-25): catalogue and exports (SCR-110), schedules with
   signed private links (SCR-111), cashflow (SCR-112) and the journal export (SCR-113).
   Files are built by the API from the same engines as the screens; this page only
   downloads them. Signed links are shown once; e-mail delivery waits for a sender. */
interface Props { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }
const FORMATS: [string, string][] = [['xlsx', 'Excel (XLSX)'], ['csv', 'CSV'], ['json', 'JSON'], ['bundle', 'Claude-ready bundle (ZIP)']];

function Preview() {
  return <section className="panel"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to export reports." /></section>;
}

function ReadOnly({ on }: { on: boolean }) {
  return on ? <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
    Read only: downloads work; saving exports, schedules and finance settings needs the right role outside demo workspaces.</div> : null;
}

/** Fetch an authenticated file and hand it to the browser. */
export async function downloadFile(path: string, workspace: string, fallbackName: string, init: RequestInit = {}) {
  const response = await fetch(`/api/v1${path}`, { ...init, credentials: 'same-origin', cache: 'no-store',
    headers: { 'X-Workspace-Id': workspace, ...(init.headers ?? {}) } });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.error?.message ?? 'The file could not be produced.');
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get('content-disposition') ?? '')?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  Object.assign(document.createElement('a'), { href: url, download: name }).click();
  URL.revokeObjectURL(url);
}

export function useRunner(onSessionExpired: () => void, refresh?: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); refresh?.(); return true; }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Something went wrong.');
      return false;
    } finally { setBusy(false); }
  }
  return { busy, error, run };
}

interface ExportRow { id: string; report_code: string; format: string; rows: number; file_name: string; size: number; created_at: string; schedule_id: string | null }

export function ReportsCatalogue({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const { filter } = useReportFilter();
  const catalogue = useApiGet<{ items: { code: string; title: string }[] }>(preview || !workspace ? null : '/reports', workspace, onSessionExpired);
  const history = useApiGet<{ items: ExportRow[] }>(preview || !workspace ? null : '/exports', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, history.retry);
  const [code, setCode] = useState('dashboard_by_month');
  const [format, setFormat] = useState('xlsx');
  if (preview) return <Preview />;
  const params = new URLSearchParams(profitPath('x', filter).split('?')[1]);
  function exportNow(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      if (readOnly) {  // demo / read-only: stream without keeping a copy
        await downloadFile(`/reports/${code}/export?${params}&format=${format}`, workspace, `${code}.${format}`);
        return;
      }
      const made = await send<{ export_id: string; file_name: string }>('POST', `/reports/${code}/run`, workspace, csrf,
        { format, params: Object.fromEntries(params) });
      await downloadFile(`/exports/${made.export_id}`, workspace, made.file_name);
    });
  }
  const title = (c: string) => catalogue.data?.items.find(i => i.code === c)?.title ?? c;
  return <>
    <ReadOnly on={readOnly} />
    {(error || catalogue.error) && <ErrorState message={error || catalogue.error!} />}
    <form className="panel batch-form" onSubmit={exportNow} aria-label="Export a report">
      <h2 className="panel-title">Export a report</h2>
      <label className="topbar-field wide-field"><span>Report</span><select value={code} onChange={e => setCode(e.target.value)}>
        {(catalogue.data?.items ?? []).map(r => <option key={r.code} value={r.code}>{r.title}</option>)}</select></label>
      <label className="topbar-field"><span>Format</span><select value={format} onChange={e => setFormat(e.target.value)}>
        {FORMATS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <button type="submit" className="primary-button" disabled={busy}><Download size={16} aria-hidden="true" />Export</button>
      <p className="tiny muted">Uses the period, entity, channel, store and currency chosen above. The Claude-ready bundle adds a
        schema and data dictionary so an assistant can read the file without guessing. Empty cells mean unknown, never zero.</p>
    </form>
    <section className="panel data-table" aria-label="Recent exports">
      <div className="table-toolbar"><h2 className="panel-title">Recent exports · kept 30 days</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Recent exports</caption>
        <thead><tr><th scope="col">Report</th><th scope="col">Format</th><th scope="col" className="numeric">Rows</th>
          <th scope="col">Created</th><th scope="col"><span className="sr-only">Download</span></th></tr></thead>
        <tbody>{(history.data?.items ?? []).map(x => <tr key={x.id}>
          <th scope="row">{title(x.report_code)}<span className="tiny muted block">{x.file_name}{x.schedule_id ? ' · scheduled' : ''}</span></th>
          <td>{x.format.toUpperCase()}</td><td className="numeric">{x.rows}</td>
          <td className="tiny"><When value={x.created_at} tz="UTC" /></td>
          <td><button type="button" className="secondary-button" aria-label={`Download ${x.file_name}`} disabled={busy}
            onClick={() => void run(() => downloadFile(`/exports/${x.id}`, workspace, x.file_name))}>Download</button></td></tr>)}
          {!history.loading && !history.data?.items.length && <tr><td colSpan={5}><EmptyState title="No saved exports" detail="Exports you run are kept here for 30 days." /></td></tr>}
        </tbody></table></div></section>
  </>;
}

interface Schedule { id: string; name: string; report_code: string; frequency: string; hour: number; timezone: string; format: string;
  destination: string; destination_ref: string | null; delivery: string; link_expires_at: string | null; last_run_at: string | null;
  next_run_at: string | null; enabled: boolean; revision: number; link?: string }

export function Schedules({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const list = useApiGet<{ items: Schedule[] }>(preview || !workspace ? null : '/report-schedules', workspace, onSessionExpired);
  const catalogue = useApiGet<{ items: { code: string; title: string }[] }>(preview || !workspace ? null : '/reports', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const empty = { name: '', report_code: 'dashboard_by_month', frequency: 'weekly', hour: '6', format: 'xlsx', destination: 'signed_link', destination_ref: '' };
  const [draft, setDraft] = useState(empty);
  const [link, setLink] = useState('');
  const [ran, setRan] = useState<string>('');
  if (preview) return <Preview />;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      const made = await send<Schedule>('POST', '/report-schedules', workspace, csrf, { ...draft, hour: Number(draft.hour),
        destination_ref: draft.destination === 'email' ? draft.destination_ref : null,
        params: { period: 'mtd' } });
      setLink(made.link ? `${window.location.origin}${made.link}` : '');
      setDraft(empty);
    });
  }
  return <>
    <ReadOnly on={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    {link && <section className="panel batch-form" role="status" aria-label="New private link"><h2 className="panel-title"><Link2 size={16} aria-hidden="true" /> Private link</h2>
      <label className="topbar-field wide-field"><span>Private link</span><input readOnly value={link} onFocus={e => e.target.select()} /></label>
      <p className="tiny">Copy it now: it is shown only once and works for 30 days for anyone who has it.</p></section>}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="New schedule">
      <h2 className="panel-title">New schedule</h2>
      <label className="topbar-field wide-field"><span>Name</span><input required maxLength={120} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
      <label className="topbar-field"><span>Report</span><select value={draft.report_code} onChange={e => setDraft({ ...draft, report_code: e.target.value })}>
        {(catalogue.data?.items ?? []).map(r => <option key={r.code} value={r.code}>{r.title}</option>)}</select></label>
      <label className="topbar-field"><span>Every</span><select value={draft.frequency} onChange={e => setDraft({ ...draft, frequency: e.target.value })}>
        <option value="daily">Day</option><option value="weekly">Monday</option><option value="monthly">1st of the month</option></select></label>
      <label className="topbar-field"><span>At hour</span><input required inputMode="numeric" pattern="^([01]?\d|2[0-3])$" value={draft.hour}
        onChange={e => setDraft({ ...draft, hour: e.target.value.trim() })} /></label>
      <label className="topbar-field"><span>Format</span><select value={draft.format} onChange={e => setDraft({ ...draft, format: e.target.value })}>
        {FORMATS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label className="topbar-field"><span>Deliver by</span><select value={draft.destination} onChange={e => setDraft({ ...draft, destination: e.target.value })}>
        <option value="signed_link">Private link</option><option value="email">E-mail (not sent yet)</option></select></label>
      {draft.destination === 'email' && <label className="topbar-field wide-field"><span>E-mail address</span><input type="email" required
        value={draft.destination_ref} onChange={e => setDraft({ ...draft, destination_ref: e.target.value })} /></label>}
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
      <p className="tiny muted">Scheduled reports cover month to date. Until background jobs run, use “Run due now”.</p>
    </form>}
    <section className="panel data-table" aria-label="Schedules">
      <div className="table-toolbar"><h2 className="panel-title">Schedules</h2>
        {!readOnly && <button type="button" className="secondary-button" disabled={busy} onClick={() => void run(async () => {
          const res = await send<{ ran: { schedule: string }[] }>('POST', '/report-schedules/run-due', workspace, csrf);
          setRan(`${res.ran.length} schedule${res.ran.length === 1 ? '' : 's'} ran`);
        })}>Run due now</button>}{ran && <span className="tiny" role="status">{ran}</span>}</div>
      <div className="table-scroll"><table><caption className="sr-only">Report schedules</caption>
        <thead><tr><th scope="col">Schedule</th><th scope="col">When</th><th scope="col">Delivery</th><th scope="col">Next run</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(s => <tr key={s.id}>
          <th scope="row">{s.name}<span className="tiny muted block">{s.report_code} · {s.format.toUpperCase()}</span></th>
          <td className="tiny">{s.frequency} at {s.hour}:00 ({s.timezone})</td>
          <td className="tiny">{s.delivery}{s.destination_ref && <span className="block">{s.destination_ref}</span>}
            {s.link_expires_at && <span className="block">link until <When value={s.link_expires_at} tz={s.timezone} /></span>}</td>
          <td className="tiny">{s.enabled ? <When value={s.next_run_at} tz={s.timezone} /> : 'Paused'}</td>
          <td>{!readOnly && <span className="inline-actions">
            {s.destination === 'signed_link' && <button type="button" className="secondary-button" disabled={busy} aria-label={`New link for ${s.name}`}
              onClick={() => void run(async () => { const r = await send<Schedule>('POST', `/report-schedules/${s.id}/renew-link`, workspace, csrf, { revision: s.revision });
                setLink(`${window.location.origin}${r.link}`); })}>New link</button>}
            <button type="button" className="secondary-button" disabled={busy} aria-label={`${s.enabled ? 'Pause' : 'Resume'} ${s.name}`}
              onClick={() => void run(() => send('PATCH', `/report-schedules/${s.id}`, workspace, csrf, { revision: s.revision, enabled: !s.enabled }))}>
              {s.enabled ? 'Pause' : 'Resume'}</button>
            <button type="button" className="secondary-button" disabled={busy} aria-label={`Delete ${s.name}`}
              onClick={() => void run(() => send('DELETE', `/report-schedules/${s.id}?revision=${s.revision}`, workspace, csrf))}>Delete</button>
          </span>}</td></tr>)}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={5}><EmptyState title="No schedules" detail="Schedule a report to receive it regularly." /></td></tr>}
        </tbody></table></div></section>
  </>;
}

interface CashRow { month: string; complete: boolean; opening: MoneyValue | null; payouts: MoneyValue | null; investments: MoneyValue | null;
  expenses: MoneyValue | null; goods: MoneyValue | null; dividends: MoneyValue | null; net: MoneyValue | null; closing: MoneyValue | null }
const ENTRY_KINDS: [string, string][] = [['opening', 'Opening balance'], ['investment', 'Investment'], ['loan', 'Loan received'],
  ['dividend', 'Dividend / drawings'], ['other_in', 'Other money in'], ['other_out', 'Other money out']];

export function Cashflow({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const { filter } = useReportFilter();
  const body = useApiGet<{ currency: string; from: string; to: string; fx_missing: boolean; rows: CashRow[]; forecast_next_net: MoneyValue | null;
    forecast_closing: MoneyValue | null; entries: { id: string; day: string; kind: string; amount: MoneyValue; note: string | null; revision: number }[] }>(
    preview || !workspace ? null : profitPath('cashflow', filter).replace('/profit/', '/finance/'), workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, body.retry);
  const [draft, setDraft] = useState({ day: '', kind: 'opening', amount: '', currency: 'INR', note: '' });
  if (preview) return <Preview />;
  const data = body.data;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/finance/cashflow/entries', workspace, csrf, { ...draft, note: draft.note || null }))
      .then(ok => { if (ok) setDraft({ ...draft, amount: '', note: '' }); });
  }
  const cols: [keyof CashRow, string][] = [['opening', 'Opening'], ['payouts', 'Payouts (est.)'], ['investments', 'Money in'],
    ['expenses', 'Operating out'], ['goods', 'Purchase orders'], ['dividends', 'Money out'], ['net', 'Net'], ['closing', 'Closing']];
  return <>
    <ReadOnly on={readOnly} />
    {(error || body.error) && <ErrorState message={error || body.error!} retry={body.error ? body.retry : undefined} />}
    {data && <section className="kpi-grid" aria-label="Cash forecast">
      <div className="kpi-card"><span className="kpi-label">Closing cash</span><strong><MoneyText value={data.rows.at(-1)?.closing ?? null} /></strong></div>
      <div className="kpi-card"><span className="kpi-label">Next month net · forecast</span><strong><MoneyText value={data.forecast_next_net} /></strong>
        <span className="tiny muted">Mean of the last 3 complete months</span></div>
      <div className="kpi-card"><span className="kpi-label">Next month closing · forecast</span><strong><MoneyText value={data.forecast_closing} /></strong></div>
    </section>}
    <section className="panel data-table" aria-label="Cashflow">
      {data?.fx_missing && <p className="table-toolbar tiny" role="status">Some amounts have no FX rate and are left out.</p>}
      <div className="table-scroll"><table><caption className="sr-only">Monthly cashflow {data?.from} to {data?.to}</caption>
        <thead><tr><th scope="col">Month</th>{cols.map(([, l]) => <th key={l} scope="col" className="numeric">{l}</th>)}</tr></thead>
        <tbody>{(data?.rows ?? []).map(r => <tr key={r.month}><th scope="row">{r.month}{!r.complete && <span className="tiny muted block">in progress</span>}</th>
          {cols.map(([k]) => <td key={k} className={`numeric${k === 'closing' ? ' strong-cell' : ''}`}><MoneyText value={r[k] as MoneyValue | null} /></td>)}</tr>)}
        </tbody></table></div>
      <div className="table-footer"><span>Payouts are estimated from net sales and channel fees until Shopify payouts are imported.
        Purchase orders count in the month they were ordered.</span></div>
    </section>
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add cash entry">
      <h2 className="panel-title">Add cash entry</h2>
      <label className="topbar-field"><span>Date</span><input type="date" required value={draft.day} onChange={e => setDraft({ ...draft, day: e.target.value })} /></label>
      <label className="topbar-field"><span>Type</span><select value={draft.kind} onChange={e => setDraft({ ...draft, kind: e.target.value })}>
        {ENTRY_KINDS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label className="topbar-field"><span>Amount</span><input required inputMode="decimal" pattern="^\d{1,14}(\.\d{1,4})?$" value={draft.amount}
        onChange={e => setDraft({ ...draft, amount: e.target.value.trim() })} /></label>
      <label className="topbar-field"><span>Currency</span><select value={draft.currency} onChange={e => setDraft({ ...draft, currency: e.target.value })}>
        {['INR', 'GBP', 'USD', 'EUR'].map(c => <option key={c}>{c}</option>)}</select></label>
      <label className="topbar-field wide-field"><span>Note</span><input maxLength={200} value={draft.note} onChange={e => setDraft({ ...draft, note: e.target.value })} /></label>
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
    </form>}
    {data && data.entries.length > 0 && <section className="panel data-table" aria-label="Cash entries">
      <div className="table-scroll"><table><caption className="sr-only">Manual cash entries</caption>
        <thead><tr><th scope="col">Date</th><th scope="col">Type</th><th scope="col" className="numeric">Amount</th><th scope="col">Note</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{data.entries.map(e => <tr key={e.id}><th scope="row">{e.day}</th><td>{ENTRY_KINDS.find(([k]) => k === e.kind)?.[1]}</td>
          <td className="numeric"><MoneyText value={e.amount} /></td><td className="tiny">{e.note ?? ''}</td>
          <td>{!readOnly && <button type="button" className="secondary-button" disabled={busy} aria-label={`Remove entry of ${e.day}`}
            onClick={() => void run(() => send('DELETE', `/finance/cashflow/entries/${e.id}?revision=${e.revision}`, workspace, csrf))}>Remove</button>}</td></tr>)}
        </tbody></table></div></section>}
  </>;
}

export function AccountingExport({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const { filter } = useReportFilter();
  const accounts = useApiGet<{ items: { pnl_line: string; default: string; account: string }[] }>(
    preview || !workspace ? null : '/finance/accounts', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, accounts.retry);
  const [edits, setEdits] = useState<Record<string, string>>({});
  if (preview) return <Preview />;
  const params = profitPath('accounting-export', filter).replace('/profit/', '/finance/');
  return <>
    <ReadOnly on={readOnly} />
    {(error || accounts.error) && <ErrorState message={error || accounts.error!} />}
    <section className="panel batch-form" aria-label="Journal export">
      <h2 className="panel-title">Journal export</h2>
      <button type="button" className="primary-button" disabled={busy}
        onClick={() => void run(() => downloadFile(params, workspace, 'journal.csv'))}><Download size={16} aria-hidden="true" />Download journal CSV</button>
      <p className="tiny muted">One balanced entry per month and store: income and costs against a channel clearing account, for the
        period chosen above. A file for your accountant; nothing is posted to an accounting system. QuickBooks and Tally import
        formats will follow once the accountant confirms them. Entries with missing COGS or FX rates are marked unavailable.</p>
      <p className="tiny muted">The settlement bridge (payouts vs their events) appears once Shopify Payments payouts are imported.</p>
    </section>
    <form className="panel data-table" aria-label="Account mapping" onSubmit={e => { e.preventDefault();
      void run(() => api('/finance/accounts', { method: 'PUT', headers: { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf },
        body: JSON.stringify({ accounts: edits }) })).then(ok => { if (ok) setEdits({}); }); }}>
      <div className="table-toolbar"><h2 className="panel-title">Account mapping</h2>
        {!readOnly && <button type="submit" className="primary-button" disabled={busy || !Object.keys(edits).length}>Save mapping</button>}</div>
      <div className="table-scroll"><table><caption className="sr-only">P&amp;L line to general-ledger account</caption>
        <thead><tr><th scope="col">P&amp;L line</th><th scope="col">Account</th></tr></thead>
        <tbody>{(accounts.data?.items ?? []).map(a => <tr key={a.pnl_line}><th scope="row">{a.pnl_line.replace(/_/g, ' ')}</th>
          <td className="wide-field"><input aria-label={`Account for ${a.pnl_line}`} maxLength={120} disabled={readOnly} value={edits[a.pnl_line] ?? a.account}
            onChange={e => setEdits({ ...edits, [a.pnl_line]: e.target.value })} /></td></tr>)}</tbody></table></div>
    </form>
  </>;
}
