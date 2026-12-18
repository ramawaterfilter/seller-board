import { useState } from 'react';
import { Download, Plus, Upload } from 'lucide-react';
import { Badge, Button, Input, Text, Textarea, When } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { downloadFile } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import type { AppliedFile, CostImportProps, Feed, ImportProblem, ImportResult } from './CostImport.Types';

/* Cost import / export and recurring feeds (SCR-023 / SCR-025, CALC-087, replica M11a).
   Validate writes nothing; Apply is enabled only for content that validated cleanly. */
const PROBLEMS: DataColumn<ImportProblem & { i: number }>[] = [
  { key: 'row', header: 'Row', rowHeader: true, cell: e => e.row },
  { key: 'field', header: 'Field', cell: e => e.field },
  { key: 'message', header: 'Problem', cell: e => e.message },
];
const HISTORY: DataColumn<AppliedFile>[] = [
  { key: 'file', header: 'File', rowHeader: true, cell: h => h.file_name },
  { key: 'source', header: 'Source', cell: h => (h.source === 'feed' ? 'Feed' : 'Upload') },
  { key: 'batches', header: 'Batches', align: 'right', cell: h => h.batches },
  { key: 'applied', header: 'Applied', cell: h => <When value={h.created_at} tz="Asia/Kolkata" /> },
];

// Feed run statuses are API codes (FETCH_FAILED); shown as "Fetch failed".
const sentence = (code: string) => { const t = code.replaceAll('_', ' ').toLowerCase(); return t.charAt(0).toUpperCase() + t.slice(1); };

function summary(r: ImportResult) {
  if (r.already_applied) return 'This file was applied earlier';
  return `${r.valid_rows} valid rows · ${r.errors.length} problems${r.unchanged ? ` · ${r.unchanged} unchanged (same cost already on that date)` : ''}${r.batches != null ? ` · ${r.batches} batches added` : ''}`;
}

export function CostImport(p: CostImportProps) {
  const history = useApiGet<{ items: AppliedFile[] }>(p.preview || !p.workspace || p.compact ? null : '/cost-import', p.workspace, p.onSessionExpired);
  const feeds = useApiGet<{ items: Feed[] }>(p.preview || !p.workspace || p.compact ? null : '/cogs-feeds', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { history.retry(); feeds.retry(); });
  const [file, setFile] = useState({ name: 'product-costs.csv', content: '' });
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  const [feed, setFeed] = useState({ name: '', url: '' });
  const [feedProblems, setFeedProblems] = useState<Feed | null>(null);
  if (p.preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to manage product costs." />;

  const go = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', '/cost-import', p.workspace, p.csrf, { mode, file_name: file.name, content: file.content });
    setResult(r); setValidated(mode === 'validate_only' && !r.errors.length ? file.content : '');
    if (mode === 'commit') p.onApplied?.();
  });
  const feedColumns: DataColumn<Feed>[] = [
    { key: 'feed', header: 'Feed', rowHeader: true, cell: f => <>{f.name}<Text block tone="muted" size="xs" breakAll>{f.url}</Text></> },
    { key: 'last-run', header: 'Last run', cell: f => <When value={f.last_run_at} tz="Asia/Kolkata" /> },
    { key: 'result', header: 'Result', cell: f => (f.last_status === 'ok' ? <Badge tone="success" label={`${f.last_rows ?? 0} batches`} />
      : f.last_status ? <Badge tone="danger" label={sentence(f.last_status)} /> : '—') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: f => !p.readOnly && <div className="flex flex-wrap gap-2">
      <Button variant="secondary" disabled={busy || !f.active} aria-label={`Run ${f.name} now`}
        onClick={() => void run(() => send('POST', `/cogs-feeds/${f.id}/run`, p.workspace, p.csrf))}>Run now</Button>
      {f.last_errors.length > 0 && <Button variant="ghost" aria-label={`Show problems of ${f.name}`} onClick={() => setFeedProblems(f)}>Problems</Button>}
      <Button variant="secondary" disabled={busy} aria-label={`${f.active ? 'Pause' : 'Resume'} ${f.name}`}
        onClick={() => void run(() => send('PATCH', `/cogs-feeds/${f.id}`, p.workspace, p.csrf, { revision: f.revision, active: !f.active }))}>
        {f.active ? 'Pause' : 'Resume'}</Button></div> },
  ];

  return <div className="flex flex-col gap-4">
    {(error || history.error || feeds.error) && <ErrorState message={error || history.error || feeds.error!}
      retry={error ? undefined : () => { history.retry(); feeds.retry(); }} />}
    <Panel title="Import product costs (CSV)"
      actions={<Button variant="secondary" disabled={busy} icon={<Download size={16} aria-hidden="true" />}
        onClick={() => void run(() => downloadFile('/cost-export', p.workspace, 'product-costs.csv'))}>Export current costs</Button>}
      footer="Rows match a product by its SKU or Shopify variant id, or by EAN / UPC in optional ean and upc columns. Validation writes nothing; applying adds one cost batch per row, and the same file is never applied twice. Cells starting with = + or @ are refused.">
      <div className="flex max-w-3xl flex-col gap-4">
        <Field label="CSV file">{c => <Input {...c} type="file" accept=".csv,text/csv" disabled={p.readOnly}
          onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ name: f.name, content }); setResult(null); }); }} />}</Field>
        <Field label="CSV content">{c => <Textarea {...c} mono rows={5} disabled={p.readOnly} value={file.content}
          placeholder="sku,receipt_date,unit_cost,currency,comment" onChange={e => { setFile({ ...file, content: e.target.value }); setResult(null); }} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy || p.readOnly || !file.content} onClick={() => go('validate_only')}>Validate rows</Button>
          <Button disabled={busy || p.readOnly || !validated || validated !== file.content} icon={<Upload size={16} aria-hidden="true" />}
            onClick={() => go('commit')}>Apply costs</Button>
        </div>
      </div>
    </Panel>
    {result && <Panel title="Import result" flush={result.errors.length > 0}>
      <Notice tone={result.already_applied ? 'info' : result.errors.length ? 'warning' : 'success'}
        className={result.errors.length ? 'mx-4 sm:mx-5' : undefined}>{summary(result)}</Notice>
      {result.errors.length > 0 && <DataTable caption="Problems" columns={PROBLEMS} rows={result.errors.map((e, i) => ({ ...e, i }))}
        rowKey={e => String(e.i)} className="mt-4" />}
    </Panel>}
    {!p.compact && <>{feedProblems && <Panel title={`Problems in the last run of ${feedProblems.name}`} flush>
      <DataTable caption="Feed problems" columns={PROBLEMS} rows={feedProblems.last_errors.map((e, i) => ({ ...e, i }))} rowKey={e => String(e.i)} />
    </Panel>}
    <Panel title="Recurring cost feeds" flush
      footer={!p.readOnly && 'Feeds use the same columns and checks as the import. Only public https addresses are allowed. Use Run now to fetch the latest file.'}>
      <DataTable caption="Cost feeds" columns={feedColumns} rows={feeds.data?.items ?? []} rowKey={f => f.id} loading={feeds.loading && !feeds.data}
        empty={{ title: 'No feeds', detail: 'Point to a published CSV (for example a Google Sheet published as CSV).' }} />
      {!p.readOnly && <form aria-label="Add feed" className="grid items-end gap-4 p-4 sm:grid-cols-3 sm:p-5" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/cogs-feeds', p.workspace, p.csrf, feed)).then(ok => { if (ok) setFeed({ name: '', url: '' }); }); }}>
        <Field label="Feed name">{c => <Input {...c} required maxLength={80} value={feed.name} onChange={e => setFeed({ ...feed, name: e.target.value })} />}</Field>
        <Field label="Published CSV address (https)">{c => <Input {...c} required type="url" pattern="^https://.+" maxLength={500}
          value={feed.url} onChange={e => setFeed({ ...feed, url: e.target.value.trim() })} />}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add feed</Button></div>
      </form>}
    </Panel>
    <Panel title="Applied files" flush>
      <DataTable caption="Applied cost files" columns={HISTORY} rows={history.data?.items ?? []} rowKey={h => h.id}
        loading={history.loading && !history.data} empty={{ title: 'Nothing applied yet', detail: 'Applied files appear here.' }} />
    </Panel></>}
  </div>;
}
