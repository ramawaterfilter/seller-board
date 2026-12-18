import { useState } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Input, Select, Text, When } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { FeedProblem, RunResult, ScreenProps, StockFeed } from './StockFeeds.Types';

/* Stock feeds (WP-15, tab of SCR-064): a published CSV (e.g. Google Sheets > File > Share >
   Publish to web > CSV) with columns sku, location, on_hand, as_of (optional). Validate writes
   nothing; a run writes all rows or none. The background worker repeats each feed on its interval. */
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;
const EVERY = [[60, 'Every hour'], [180, 'Every 3 hours'], [360, 'Every 6 hours'], [720, 'Every 12 hours'], [1440, 'Daily']] as const;
const PROBLEMS: DataColumn<FeedProblem & { i: number }>[] = [
  { key: 'row', header: 'Row', rowHeader: true, cell: e => e.row || '—' },
  { key: 'field', header: 'Field', cell: e => e.field },
  { key: 'message', header: 'Problem', cell: e => e.message },
];
const label = (status: string) => status.replaceAll('_', ' ').toLowerCase();
const sentence = (status: string) => label(status).replace(/^./, c => c.toUpperCase());
const every = (minutes: number) => EVERY.find(([m]) => m === minutes)?.[1] ?? `Every ${minutes} min`;

function summary(name: string, r: RunResult, dry: boolean) {
  if (r.status !== 'ok') return `${name}: ${label(r.status)}${r.problems.length ? ` · ${r.problems.length} problem${r.problems.length === 1 ? '' : 's'}, nothing written` : ''}`;
  const skipped = [r.skipped.not_stock && `${r.skipped.not_stock} not-stock rows`,
    r.skipped.shopify_counts && `${r.skipped.shopify_counts} rows for warehouses counted from Shopify`].filter(Boolean).join(' · ');
  return `${name}: ${r.valid_rows} rows OK${dry ? ' · ready to run' : ` · ${r.snapshots} stock counts written`}${skipped ? ` · skipped ${skipped}` : ''}`;
}

export function StockFeeds(p: ScreenProps) {
  const feeds = useApiGet<{ items: StockFeed[] }>(p.preview || !p.workspace ? null : '/inventory/stock-feeds', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, feeds.retry);
  const [draft, setDraft] = useState({ name: '', url: '', interval_minutes: 360 });
  const [result, setResult] = useState<{ text: string; ok: boolean; problems: FeedProblem[] } | null>(null);
  if (p.preview) return <Panel title="Stock feeds"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage stock feeds" /></Panel>;

  const act = (f: StockFeed, kind: 'validate' | 'run') => void run(async () => {
    const r = await send<RunResult>('POST', `/inventory/stock-feeds/${f.id}/${kind}`, p.workspace, p.csrf);
    setResult({ text: summary(f.name, r, kind === 'validate'), ok: r.status === 'ok', problems: r.problems });
  });
  const columns: DataColumn<StockFeed>[] = [
    { key: 'feed', header: 'Feed', rowHeader: true, cell: f => <>{f.name}<Text block tone="muted" size="xs" breakAll>{f.url}</Text></> },
    { key: 'every', header: 'Schedule', cell: f => (f.active ? every(f.interval_minutes) : 'Paused') },
    { key: 'last-run', header: 'Last run', cell: f => <When value={f.last_run_at} tz={TZ} /> },
    { key: 'result', header: 'Result', cell: f => (f.last_status === 'ok' ? <Badge tone="success" label={`${f.last_rows ?? 0} rows`} />
      : f.last_status === 'running' ? <Badge tone="info" label="Running" />
      : f.last_status ? <Badge tone="danger" label={sentence(f.last_status)} /> : '—') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: f => !p.readOnly && <div className="flex flex-wrap gap-2">
      <Button variant="secondary" disabled={busy} aria-label={`Validate ${f.name}`} onClick={() => act(f, 'validate')}>Validate</Button>
      <Button variant="secondary" disabled={busy || !f.active} aria-label={`Run ${f.name} now`} onClick={() => act(f, 'run')}>Run now</Button>
      {f.last_run && f.last_run.problems.length > 0 && <Button variant="ghost" aria-label={`Show problems of ${f.name}`}
        onClick={() => setResult({ text: `${f.name}: last ${f.last_run!.trigger} run · ${label(f.last_run!.status)}`, ok: false, problems: f.last_run!.problems })}>Problems</Button>}
      <Button variant="ghost" disabled={busy} aria-label={`${f.active ? 'Pause' : 'Resume'} ${f.name}`}
        onClick={() => void run(() => send('PATCH', `/inventory/stock-feeds/${f.id}`, p.workspace, p.csrf, { revision: f.revision, active: !f.active }))}>
        {f.active ? 'Pause' : 'Resume'}</Button></div> },
  ];

  return <div className="flex flex-col gap-4">
    {p.readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change inventory</Notice>}
    {(error || feeds.error) && <ErrorState message={error || feeds.error!} retry={feeds.error ? feeds.retry : undefined} />}
    {result && <Panel title="Feed result" flush={result.problems.length > 0}>
      <Notice tone={result.ok ? 'success' : 'warning'} className={result.problems.length ? 'mx-4 sm:mx-5' : undefined}>{result.text}</Notice>
      {result.problems.length > 0 && <DataTable caption="Feed problems" columns={PROBLEMS} rows={result.problems.map((e, i) => ({ ...e, i }))}
        rowKey={e => String(e.i)} className="mt-4" />}
    </Panel>}
    <Panel title="Stock feeds" flush
      footer="Columns: sku, location, on_hand, as_of (optional date; default today). New locations appear under Warehouses & locations after a check; map them there, then run. Only public https addresses are allowed.">
      {(feeds.data || !feeds.error) && <DataTable caption="Stock feeds" columns={columns} rows={feeds.data?.items ?? []} rowKey={f => f.id}
        loading={feeds.loading && !feeds.data} empty={{ title: 'No stock feeds', detail: p.readOnly ? 'No feeds are set up in this workspace'
          : 'Publish a Google Sheet as CSV and paste its link below' }} />}
      {!p.readOnly && <form aria-label="Add stock feed" className="grid items-end gap-4 p-4 sm:grid-cols-4 sm:p-5" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/inventory/stock-feeds', p.workspace, p.csrf, draft)).then(ok => { if (ok) setDraft({ name: '', url: '', interval_minutes: 360 }); }); }}>
        <Field label="Feed name">{c => <Input {...c} required maxLength={80} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} />}</Field>
        <Field label="Published CSV address (https)">{c => <Input {...c} required type="url" pattern="^https://.+" maxLength={500}
          value={draft.url} onChange={e => setDraft({ ...draft, url: e.target.value.trim() })} />}</Field>
        <Field label="Refresh">{c => <Select {...c} value={draft.interval_minutes}
          onChange={e => setDraft({ ...draft, interval_minutes: Number(e.target.value) })}>
          {EVERY.map(([m, text]) => <option key={m} value={m}>{text}</option>)}</Select>}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add feed</Button></div>
      </form>}
    </Panel>
  </div>;
}
