import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Button, Input, Select, Text, When } from '../../../components/atoms';
import { ConfirmDelete, Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { Schedule, SchedulesProps } from './Schedules.Types';

/* Report schedules with signed private links (SCR-111, WP-25). A new link is shown once;
   e-mail delivery waits for a sender. */
const FORMATS: [string, string][] = [['xlsx', 'Excel (XLSX)'], ['csv', 'CSV'], ['json', 'JSON'], ['bundle', 'Claude-ready bundle (ZIP)']];
// Same wording as the "Every" choices in the form below.
const FREQUENCY: Record<string, string> = { daily: 'Every day', weekly: 'Every Monday', monthly: '1st of the month' };
const EMPTY = { name: '', report_code: 'dashboard_by_month', frequency: 'weekly', hour: '6', format: 'xlsx', destination: 'signed_link', destination_ref: '' };

export function Schedules({ workspace, preview, onSessionExpired, csrf, readOnly }: SchedulesProps) {
  const list = useApiGet<{ items: Schedule[] }>(preview || !workspace ? null : '/report-schedules', workspace, onSessionExpired);
  const catalogue = useApiGet<{ items: { code: string; title: string }[] }>(preview || !workspace ? null : '/reports', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const [draft, setDraft] = useState(EMPTY);
  const [link, setLink] = useState('');
  const [ran, setRan] = useState<string>('');
  if (preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to schedule reports." />;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      const made = await send<Schedule>('POST', '/report-schedules', workspace, csrf, { ...draft, hour: Number(draft.hour),
        destination_ref: draft.destination === 'email' ? draft.destination_ref : null,
        params: { period: 'mtd' } });
      setLink(made.link ? `${window.location.origin}${made.link}` : '');
      setDraft(EMPTY);
    });
  }
  const reportTitle = (c: string) => catalogue.data?.items.find(i => i.code === c)?.title ?? c;
  const columns: DataColumn<Schedule>[] = [
    { key: 'schedule', header: 'Schedule', rowHeader: true, cell: s => <>{s.name}<Text block tone="muted" size="xs">{reportTitle(s.report_code)} · {s.format.toUpperCase()}</Text></> },
    { key: 'when', header: 'When', cell: s => `${FREQUENCY[s.frequency] ?? s.frequency} at ${s.hour}:00 (${s.timezone})` },
    { key: 'delivery', header: 'Delivery', cell: s => <>{s.delivery}{s.destination_ref && <Text block size="xs" tone="muted">{s.destination_ref}</Text>}
      {s.link_expires_at && <Text block size="xs" tone="muted">link until <When value={s.link_expires_at} tz={s.timezone} /></Text>}</> },
    { key: 'next', header: 'Next run', cell: s => (s.enabled ? <When value={s.next_run_at} tz={s.timezone} /> : 'Paused') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: s => !readOnly && <div className="flex flex-wrap gap-2">
      {s.destination === 'signed_link' && <Button variant="secondary" disabled={busy} aria-label={`New link for ${s.name}`}
        onClick={() => void run(async () => { const r = await send<Schedule>('POST', `/report-schedules/${s.id}/renew-link`, workspace, csrf, { revision: s.revision });
          setLink(`${window.location.origin}${r.link}`); })}>New link</Button>}
      <Button variant="secondary" disabled={busy} aria-label={`${s.enabled ? 'Pause' : 'Resume'} ${s.name}`}
        onClick={() => void run(() => send('PATCH', `/report-schedules/${s.id}`, workspace, csrf, { revision: s.revision, enabled: !s.enabled }))}>
        {s.enabled ? 'Pause' : 'Resume'}</Button>
      <ConfirmDelete name={s.name} busy={busy}
        onConfirm={() => void run(() => send('DELETE', `/report-schedules/${s.id}?revision=${s.revision}`, workspace, csrf))} />
    </div> },
  ];
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: downloads work; saving exports, schedules and finance settings needs the right role outside demo workspaces.</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    {link && <div role="status"><Panel title="New private link" footer="Copy it now: it is shown only once and works for 30 days for anyone who has it.">
      <Field label="Private link">{f => <Input {...f} readOnly value={link} onFocus={e => e.target.select()} />}</Field>
    </Panel></div>}
    {!readOnly && <Panel title="New schedule" onSubmit={submit} footer="Scheduled reports cover month to date. Until background jobs run, use “Run due now”.">
      <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Name" className="sm:col-span-2">{f => <Input {...f} required maxLength={120} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} />}</Field>
        <Field label="Report" className="sm:col-span-2">{f => <Select {...f} value={draft.report_code} onChange={e => setDraft({ ...draft, report_code: e.target.value })}>
          {(catalogue.data?.items ?? []).map(r => <option key={r.code} value={r.code}>{r.title}</option>)}</Select>}</Field>
        <Field label="Every">{f => <Select {...f} value={draft.frequency} onChange={e => setDraft({ ...draft, frequency: e.target.value })}>
          <option value="daily">Day</option><option value="weekly">Monday</option><option value="monthly">1st of the month</option></Select>}</Field>
        <Field label="At hour">{f => <Input {...f} required inputMode="numeric" pattern="^([01]?\d|2[0-3])$" value={draft.hour}
          onChange={e => setDraft({ ...draft, hour: e.target.value.trim() })} />}</Field>
        <Field label="Format">{f => <Select {...f} value={draft.format} onChange={e => setDraft({ ...draft, format: e.target.value })}>
          {FORMATS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        <Field label="Deliver by">{f => <Select {...f} value={draft.destination} onChange={e => setDraft({ ...draft, destination: e.target.value })}>
          <option value="signed_link">Private link</option><option value="email">E-mail (not sent yet)</option></Select>}</Field>
        {draft.destination === 'email' && <Field label="E-mail address" className="sm:col-span-2">{f => <Input {...f} type="email" required
          value={draft.destination_ref} onChange={e => setDraft({ ...draft, destination_ref: e.target.value })} />}</Field>}
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add</Button></div>
      </div>
    </Panel>}
    <Panel title="Schedules" flush actions={<>
      {!readOnly && <Button variant="secondary" disabled={busy} onClick={() => void run(async () => {
        const res = await send<{ ran: { schedule: string }[] }>('POST', '/report-schedules/run-due', workspace, csrf);
        setRan(`${res.ran.length} schedule${res.ran.length === 1 ? '' : 's'} ran`);
      })}>Run due now</Button>}
      {ran && <span role="status"><Text size="xs" tone="muted">{ran}</Text></span>}</>}>
      <DataTable caption="Report schedules" columns={columns} rows={list.data?.items ?? []} rowKey={s => s.id} loading={list.loading && !list.data}
        empty={{ title: 'No schedules', detail: 'Schedule a report to receive it regularly.' }} />
    </Panel>
  </div>;
}
