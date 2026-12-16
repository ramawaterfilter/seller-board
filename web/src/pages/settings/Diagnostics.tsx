import { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import type { Grant } from '../../api';
import { EmptyState, ErrorState, StatusBadge, When } from '../../components/ui';
import { ViewTabs } from '../../components/ui/ViewTabs';
import { send } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { useRunner } from '../../hooks/useRunner';
import { ParallelRun } from './ParallelRun';

/* SCR-114 Diagnostics (admin; REQ-156, REQ-175). Sync-job history and data freshness per store.
   Provider error bodies never reach the browser: a failed job shows its stable error code only.
   Missing data is "Missing", never 0; stale sources keep their last values (CALC-013). */
interface Props { workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void }

interface Job { id: string; connector_id: string; connector_name: string; store_id: string | null; store_name: string | null;
  job_type: string; state: string; queued_at: string | null; started_at: string | null; finished_at: string | null;
  duration_seconds: number | string | null; records: number | null; error_code: string | null }
type Status = 'FRESH' | 'STALE' | 'MISSING';
interface Source { source: string; last: string | null; age_hours: string | null; status: Status }
interface Freshness { as_of: string; max_age_hours: number;
  stores: { store_id: string; store_name: string; channel: string; timezone: string; sources: Source[] }[]; workspace: Source[] }

const TABS = ['Sync jobs', 'Freshness', 'Parallel run'];
const DAYS: [string, string][] = [['1', 'Last 24 hours'], ['7', 'Last 7 days'], ['30', 'Last 30 days']];
const STATES: [string, string][] = [['', 'All'], ['failed', 'Failed'], ['succeeded', 'Succeeded'], ['running', 'Running'], ['queued', 'Queued']];
const SOURCE_LABELS: Record<string, string> = { orders: 'Orders', refunds: 'Refunds', fees: 'Fees', ad_spend: 'Ad spend',
  connector: 'Connector sync', connector_sync: 'Connector sync', sync: 'Connector sync', fx_rates: 'FX rates', fx: 'FX rates' };
const label = (s: string) => SOURCE_LABELS[s] ?? s.replaceAll('_', ' ');

function JobStatus({ state }: { state: string }) {
  const tone = state === 'succeeded' ? 'success' : state === 'failed' ? 'danger' : state === 'running' ? 'info' : 'neutral';
  return <StatusBadge tone={tone} label={state.charAt(0).toUpperCase() + state.slice(1)} />;
}

function duration(s: Job['duration_seconds']) {
  if (s === null || s === undefined || s === '') return '—';
  const n = Number(s); // ponytail: a duration, not money — whole seconds are enough for display
  return n >= 60 ? `${Math.floor(n / 60)} min ${Math.round(n % 60)} s` : `${Math.round(n)} s`;
}

function FreshStatus({ s, tz }: { s: Source; tz: string }) {
  if (s.status === 'FRESH') return <StatusBadge tone="success" label="Fresh" />;
  if (s.status === 'MISSING') return <StatusBadge tone="neutral" label="Missing" />;
  return <><StatusBadge tone="warning" label="Stale" />
    {s.last && <span className="tiny block">since <When value={s.last} tz={tz} /></span>}</>;
}

function SourceTable({ title, tz, sources }: { title: string; tz: string; sources: Source[] }) {
  return <section className="panel data-table" aria-label={title}>
    <div className="table-toolbar"><h3 className="panel-title">{title}</h3><span className="tiny muted">Times in {tz}</span></div>
    <div className="table-scroll"><table><caption className="sr-only">Data freshness for {title}</caption>
      <thead><tr><th scope="col">Source</th><th scope="col">Last update</th><th scope="col" className="numeric">Age</th><th scope="col">Status</th></tr></thead>
      <tbody>{sources.map(s => <tr key={s.source}><th scope="row">{label(s.source)}</th>
        <td>{s.last ? <When value={s.last} tz={tz} /> : 'Missing'}</td>
        <td className="numeric">{s.age_hours === null ? '—' : `${s.age_hours} h`}</td>
        <td><FreshStatus s={s} tz={tz} /></td></tr>)}</tbody></table></div>
  </section>;
}

export function Diagnostics(p: Props) {
  const [tab, setTab] = useState(TABS[0]);
  const [days, setDays] = useState('7');
  const [state, setState] = useState('');
  const off = p.preview || !p.workspace;
  const jobs = useApiGet<{ as_of: string; items: Job[] }>(off || tab !== TABS[0] ? null
    : `/diagnostics/jobs?days=${days}${state ? `&state=${state}` : ''}`, p.workspace, p.onSessionExpired);
  const fresh = useApiGet<Freshness>(off || tab !== TABS[1] ? null : '/diagnostics/freshness?max_age_hours=24', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, jobs.retry);
  const [notice, setNotice] = useState('');
  if (p.preview) return <section className="panel"><EmptyState title="Preview shows the layout only" detail="Sign in as an administrator to see sync jobs and data freshness." /></section>;

  function retry(j: Job) {
    setNotice('');
    void run(() => send('POST', `/connectors/shopify/${j.connector_id}/sync`, p.workspace, p.csrf))
      .then(ok => { if (ok) setNotice(`Sync queued for ${j.connector_name}.`); });
  }
  const items = jobs.data?.items ?? [];
  return <>
    <ViewTabs tabs={TABS} active={tab} onSelect={setTab} />
    {tab === TABS[2] ? <ParallelRun {...p} /> : tab === TABS[0] ? <>
      {(error || jobs.error) && <ErrorState message={error || jobs.error!} retry={jobs.error ? jobs.retry : undefined} />}
      {notice && <p role="status" className="tiny">{notice}</p>}
      <section className="panel data-table" aria-label="Sync jobs">
        <div className="table-toolbar"><h2 className="panel-title">Sync jobs</h2>
          <div className="inline-actions">
            <label className="topbar-field"><span>Period</span><select value={days} onChange={e => setDays(e.target.value)}>
              {DAYS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            <label className="topbar-field"><span>Status</span><select value={state} onChange={e => setState(e.target.value)}>
              {STATES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></div></div>
        <div className="table-scroll"><table><caption className="sr-only">Connector sync jobs, newest first</caption>
          <thead><tr><th scope="col">Connector</th><th scope="col">Job type</th><th scope="col">Started</th><th scope="col" className="numeric">Duration</th>
            <th scope="col" className="numeric">Records</th><th scope="col">Status</th><th scope="col">Error code</th>
            <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{items.map(j => <tr key={j.id}>
            <th scope="row">{j.connector_name}<span className="tiny muted block">{j.store_name ?? 'No store linked'}</span></th>
            <td>{j.job_type.replaceAll('_', ' ')}</td>
            <td><When value={j.started_at} tz="UTC" /></td>
            <td className="numeric">{duration(j.duration_seconds)}</td>
            <td className="numeric">{j.records ?? '—'}</td>
            <td><JobStatus state={j.state} /></td>
            <td>{j.error_code ? <><code>{j.error_code}</code><span className="tiny muted block">Details redacted</span></> : '—'}</td>
            <td>{j.state === 'failed' && <button type="button" className="secondary-button" disabled={busy}
              aria-label={`Retry ${j.job_type.replaceAll('_', ' ')} sync for ${j.connector_name}`} onClick={() => retry(j)}>
              <RefreshCw size={16} aria-hidden="true" />Retry</button>}</td></tr>)}
            {!jobs.loading && !jobs.error && !items.length && <tr><td colSpan={8}><EmptyState title="No sync jobs in this period"
              detail="Change the period or status filter. Connectors queue a job each time a sync runs." /></td></tr>}
          </tbody></table></div>
        <div className="table-footer"><span>Times are shown in UTC. Provider error messages are never displayed; use the error code with the runbook.</span></div>
      </section>
    </> : <>
      {fresh.error && <ErrorState message={fresh.error} retry={fresh.retry} />}
      <h2 className="panel-title">Data freshness</h2>
      <p className="info-note">A source is stale after {fresh.data?.max_age_hours ?? 24} hours without an update. Stale sources keep their last
        values in every report; they are never treated as zero (CALC-013). A source that has never delivered data shows as Missing.</p>
      {fresh.data?.stores.map(s => <SourceTable key={s.store_id} title={`${s.store_name} · ${s.channel}`} tz={s.timezone} sources={s.sources} />)}
      {fresh.data && <SourceTable title="Workspace" tz="UTC" sources={fresh.data.workspace} />}
      {fresh.data && !fresh.data.stores.length && <EmptyState title="No stores connected" detail="Connect a store under Channels to track its data freshness." />}
    </>}
  </>;
}
