import { useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Badge, Button, Select, Text, When } from '../../../components/atoms';
import { Field, Notice, Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import type { Alert, AlertList, AlertsProps } from './Alerts.Types';

/* Alerts dashboard (WP-17, SCR-076). Checks run once on open for users who may manage alerts;
   ad alerts cover spend only. */
const CATEGORY_LABELS: Record<string, string> = { inventory: 'Inventory', financial: 'Financial', advertising: 'Ad spend',
  system: 'Data sources', product: 'Product', performance: 'Performance' };

export function Alerts({ workspace, preview, onSessionExpired, csrf, readOnly }: AlertsProps) {
  const { filter } = useReportFilter();
  const [status, setStatus] = useState<'open' | 'resolved' | 'all'>('open');
  const [priority, setPriority] = useState('');
  // checks run once on open; the list waits for them (one load, not one before and one after)
  const auto = !preview && !!workspace && !readOnly;
  const [checked, setChecked] = useState(!auto);
  const list = useApiGet<AlertList>(preview || !workspace || !checked ? null : `/alerts?status=${status}&priority=${priority}`, workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const [result, setResult] = useState<{ raised: number; cleared: number } | null>(null);
  const ran = useRef(false);
  const check = () => void run(async () => setResult(await send('POST',
    profitPath('run', filter).replace('/profit/', '/alerts/'), workspace, csrf))).finally(() => setChecked(true));
  useEffect(() => { if (auto && !ran.current) { ran.current = true; check(); } });
  if (preview) return <Panel title="Alerts"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load exceptions" /></Panel>;
  const data = list.data;
  const tz = data?.timezone ?? 'UTC';
  const columns: DataColumn<Alert>[] = [
    { key: 'alert', header: 'Alert', rowHeader: true, cell: a => <>{a.description}
      <Text block tone="muted" size="xs">{a.label} · {CATEGORY_LABELS[a.category] ?? a.category}</Text>
      {a.comment && <Text block size="xs">{a.comment}</Text>}</> },
    { key: 'priority', header: 'Priority', cell: a => <>
      <Badge tone={a.priority === 'major' ? 'danger' : 'warning'} label={a.priority === 'major' ? 'Major' : 'Minor'} />
      {a.escalated && <Text block size="xs">Escalated</Text>}</> },
    { key: 'raised', header: 'Raised', cell: a => <Text size="xs"><When value={a.raised_at} tz={tz} />
      {a.resolved_at && <Text block size="xs">Resolved <When value={a.resolved_at} tz={tz} /></Text>}</Text> },
    { key: 'delivery', header: 'Delivery', cell: a => Object.entries(a.delivered).map(([k, v]) => <Text key={k} block size="xs">
      {k === 'in_app' ? 'In-app' : 'E-mail'}{v === 'not_configured' ? ': not configured' : ''}</Text>) },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: a => !readOnly && !a.resolved_at && <Button
      variant="secondary" disabled={busy} aria-label={`Resolve: ${a.description}`}
      onClick={() => void run(() => send('POST', `/alerts/${a.id}/resolve`, workspace, csrf, { revision: a.revision }))}>Resolve</Button> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change alerts or claims</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {data && <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Open alerts by category">
      {Object.entries(CATEGORY_LABELS).filter(([k]) => data.open_by_category[k]).map(([k, label]) => {
        const n = data.open_by_category[k];
        return <StatCard key={k} label={label} value={n.major + n.minor} detail={`${n.major} major · ${n.minor} minor`} />;
      })}
    </section>}
    <Panel title="Alerts" flush
      actions={<>
        <Field label="Status">{c => <Select {...c} value={status} onChange={e => setStatus(e.target.value as typeof status)}>
          <option value="open">Open</option><option value="resolved">Resolved</option><option value="all">All</option></Select>}</Field>
        <Field label="Priority">{c => <Select {...c} value={priority} onChange={e => setPriority(e.target.value)}>
          <option value="">All</option><option value="major">Major</option><option value="minor">Minor</option></Select>}</Field>
        {!readOnly && <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy} icon={<RefreshCw size={16} aria-hidden="true" />} onClick={check}>Run checks</Button>
          <Button variant="secondary" disabled={busy || !data?.items.some(a => !a.resolved_at)}
            onClick={() => void run(() => send('POST', '/alerts/resolve-all', workspace, csrf, {}))}>Resolve all</Button></div>}
        {result && <div role="status"><Text tone="muted" size="xs">{result.raised} new · {result.cleared} cleared</Text></div>}
      </>}
      footer="Repeat findings are suppressed within each rule's repeat window; alerts clear themselves when the condition goes away. Ad alerts cover spend only.">
      <DataTable caption="Alerts" columns={columns} rows={data?.items ?? []} rowKey={a => a.id} loading={list.loading && !data}
        empty={{ title: 'No alerts', detail: status === 'open' ? 'Nothing needs attention right now' : 'No alerts match these filters' }} />
    </Panel>
  </div>;
}
