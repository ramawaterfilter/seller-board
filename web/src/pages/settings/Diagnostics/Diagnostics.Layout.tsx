import { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Badge, Button, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { Tabs } from '../../../components/molecules/Tabs';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { When } from '../../../components/ui';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import { ParallelRun } from './Parts/ParallelRun';
import type { DiagnosticsProps, Freshness, Job, Source } from './Diagnostics.Types';

/* SCR-114 Diagnostics (admin; REQ-156, REQ-175). Sync-job history and data freshness per store.
   Provider error bodies never reach the browser: a failed job shows its stable error code only.
   Missing data is "Missing", never 0; stale sources keep their last values (CALC-013). */
const TABS = [{ id: 'jobs', label: 'Sync jobs' }, { id: 'fresh', label: 'Freshness' }, { id: 'parallel', label: 'Parallel run' }] as const;
type Tab = typeof TABS[number]['id'];
const DAYS: [string, string][] = [['1', 'Last 24 hours'], ['7', 'Last 7 days'], ['30', 'Last 30 days']];
const STATES: [string, string][] = [['', 'All'], ['failed', 'Failed'], ['succeeded', 'Succeeded'], ['running', 'Running'], ['queued', 'Queued']];
const SOURCE_LABELS: Record<string, string> = { orders: 'Orders', refunds: 'Refunds', fees: 'Fees', ad_spend: 'Ad spend',
  connector: 'Connector sync', connector_sync: 'Connector sync', sync: 'Connector sync', fx_rates: 'FX rates', fx: 'FX rates' };
const label = (s: string) => SOURCE_LABELS[s] ?? s.replaceAll('_', ' ');

function JobStatus({ state }: { state: string }) {
  const tone = state === 'succeeded' ? 'success' : state === 'failed' ? 'danger' : state === 'running' ? 'info' : 'neutral';
  return <Badge tone={tone} label={state.charAt(0).toUpperCase() + state.slice(1)} />;
}

function duration(s: Job['duration_seconds']) {
  if (s === null || s === undefined || s === '') return '—';
  const n = Number(s); // ponytail: a duration, not money — whole seconds are enough for display
  return n >= 60 ? `${Math.floor(n / 60)} min ${Math.round(n % 60)} s` : `${Math.round(n)} s`;
}

function FreshStatus({ s, tz }: { s: Source; tz: string }) {
  if (s.status === 'FRESH') return <Badge tone="success" label="Fresh" />;
  if (s.status === 'MISSING') return <Badge tone="neutral" label="Missing" />;
  return <><Badge tone="warning" label="Stale" />
    {s.last && <Text size="xs" tone="muted" block>since <When value={s.last} tz={tz} /></Text>}</>;
}

function SourceTable({ title, tz, sources }: { title: string; tz: string; sources: Source[] }) {
  const columns: DataColumn<Source>[] = [
    { key: 'source', header: 'Source', rowHeader: true, cell: s => label(s.source) },
    { key: 'last', header: 'Last update', cell: s => (s.last ? <When value={s.last} tz={tz} /> : 'Missing') },
    { key: 'age', header: 'Age', align: 'right', cell: s => (s.age_hours === null ? '—' : `${s.age_hours} h`) },
    { key: 'status', header: 'Status', cell: s => <FreshStatus s={s} tz={tz} /> },
  ];
  return <Panel title={title} flush actions={<Text size="xs" tone="muted">Times in {tz}</Text>}>
    <DataTable caption={`Data freshness for ${title}`} columns={columns} rows={sources} rowKey={s => s.source} />
  </Panel>;
}

export function Diagnostics(p: DiagnosticsProps) {
  const [tab, setTab] = useState<Tab>('jobs');
  const [days, setDays] = useState('7');
  const [state, setState] = useState('');
  const off = p.preview || !p.workspace;
  const jobs = useApiGet<{ as_of: string; items: Job[] }>(off || tab !== 'jobs' ? null
    : `/diagnostics/jobs?days=${days}${state ? `&state=${state}` : ''}`, p.workspace, p.onSessionExpired);
  const fresh = useApiGet<Freshness>(off || tab !== 'fresh' ? null : '/diagnostics/freshness?max_age_hours=24', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, jobs.retry);
  const [notice, setNotice] = useState('');
  if (p.preview) return <Panel title="Diagnostics"><EmptyState title="Preview shows the layout only"
    detail="Sign in as an administrator to see sync jobs and data freshness." /></Panel>;

  function retry(j: Job) {
    setNotice('');
    void run(() => send('POST', `/connectors/shopify/${j.connector_id}/sync`, p.workspace, p.csrf))
      .then(ok => { if (ok) setNotice(`Sync queued for ${j.connector_name}.`); });
  }
  const items = jobs.data?.items ?? [];
  const jobColumns: DataColumn<Job>[] = [
    { key: 'connector', header: 'Connector', rowHeader: true, cell: j => <>{j.connector_name}
      <Text size="xs" tone="muted" block>{j.store_name ?? 'No store linked'}</Text></> },
    { key: 'type', header: 'Job type', cell: j => j.job_type.replaceAll('_', ' ') },
    { key: 'started', header: 'Started', cell: j => <When value={j.started_at} tz="UTC" /> },
    { key: 'duration', header: 'Duration', align: 'right', cell: j => duration(j.duration_seconds) },
    { key: 'records', header: 'Records', align: 'right', cell: j => j.records ?? '—' },
    { key: 'status', header: 'Status', cell: j => <JobStatus state={j.state} /> },
    { key: 'error', header: 'Error code', cell: j => (j.error_code ? <><Text mono>{j.error_code}</Text>
      <Text size="xs" tone="muted" block>Details redacted</Text></> : '—') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: j => j.state === 'failed' && <Button variant="secondary"
      disabled={busy} icon={<RefreshCw size={16} aria-hidden="true" />}
      aria-label={`Retry ${j.job_type.replaceAll('_', ' ')} sync for ${j.connector_name}`} onClick={() => retry(j)}>Retry</Button> },
  ];
  return <div className="flex flex-col gap-4">
    <Tabs label="Diagnostics views" tabs={TABS} active={tab} onSelect={setTab} idPrefix="diag" />
    <div role="tabpanel" id={`diag-panel-${tab}`} aria-labelledby={`diag-tab-${tab}`} className="flex flex-col gap-4">
      {tab === 'parallel' ? <ParallelRun {...p} /> : tab === 'jobs' ? <>
        {(error || jobs.error) && <ErrorState message={error || jobs.error!} retry={jobs.error ? jobs.retry : undefined} />}
        {notice && <Notice tone="success">{notice}</Notice>}
        <Panel title="Sync jobs" flush footer="Times are shown in UTC. Provider error messages are never displayed; use the error
          code with the runbook." actions={<>
            <Field label="Period">{f => <Select {...f} value={days} onChange={e => setDays(e.target.value)}>
              {DAYS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
            <Field label="Status">{f => <Select {...f} value={state} onChange={e => setState(e.target.value)}>
              {STATES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field></>}>
          <DataTable caption="Connector sync jobs, newest first" columns={jobColumns} rows={jobs.error ? [] : items}
            rowKey={j => j.id} loading={jobs.loading && !jobs.data} empty={{ title: 'No sync jobs in this period',
              detail: 'Change the period or status filter. Connectors queue a job each time a sync runs.' }} />
        </Panel>
      </> : <>
        {fresh.error && <ErrorState message={fresh.error} retry={fresh.retry} />}
        <Notice>A source is stale after {fresh.data?.max_age_hours ?? 24} hours without an update. Stale sources keep their last
          values in every report; they are never treated as zero (CALC-013). A source that has never delivered data shows as
          Missing.</Notice>
        {fresh.data?.stores.map(s => <SourceTable key={s.store_id} title={`${s.store_name} · ${s.channel}`} tz={s.timezone}
          sources={s.sources} />)}
        {fresh.data && <SourceTable title="Workspace" tz="UTC" sources={fresh.data.workspace} />}
        {fresh.data && !fresh.data.stores.length && <EmptyState title="No stores connected"
          detail="Connect a store under Channels to track its data freshness." />}
      </>}
    </div>
  </div>;
}
