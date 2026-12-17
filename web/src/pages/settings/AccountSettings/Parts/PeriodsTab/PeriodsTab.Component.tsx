// SCR-101 Periods (REQ-174, F-D09; CALC-024, GV-025): months are closed by finance; a closed month
// keeps its totals, late facts post to the earliest open month with ORIGINAL:<month> lineage.
import { useCallback, useEffect, useState } from 'react';
import { Lock, LockOpen, Plus } from 'lucide-react';
import { api } from '../../../../../services/http';
import { Badge, Button, Input, Text, When } from '../../../../../components/atoms';
import { Field, Notice, Panel } from '../../../../../components/molecules';
import { DataTable, type DataColumn } from '../../../../../components/organisms';
import type { Drift, LatePosting, Period, PeriodsTabProps } from './PeriodsTab.Types';

export function PeriodsTab({ workspace, tz, write, fail, canClose, canReopen, disabled }: PeriodsTabProps) {
  const [periods, setPeriods] = useState<Period[]>([]);
  const [late, setLate] = useState<LatePosting[]>([]);
  const [month, setMonth] = useState('');
  const [check, setCheck] = useState<Drift | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    try {
      const body = await api<{ periods: Period[]; late_postings: LatePosting[] }>('/periods',
        { headers: { 'X-Workspace-Id': workspace } });
      setPeriods(body.periods); setLate(body.late_postings);
    } catch (err) { fail(err, 'Could not load the periods.'); }
    finally { setLoading(false); }
  }, [workspace, fail]);
  useEffect(() => { void load(); }, [load]);

  const act = async (path: string, body: object, success: string) => {
    if (await write('POST', path, body, success, false)) await load();
  };
  const verify = async (p: Period) => {
    try {
      setCheck(await api<Drift>(`/periods/${p.id}/drift`, { headers: { 'X-Workspace-Id': workspace } }));
    } catch (err) { fail(err, 'Could not check the period.'); }
  };

  const columns: DataColumn<Period>[] = [
    { key: 'month', header: 'Month', rowHeader: true, cell: p => p.period_key },
    { key: 'status', header: 'Status', cell: p => <Badge tone={p.is_closed ? 'neutral' : 'success'}
      label={p.is_closed ? 'Closed' : 'Open'} /> },
    { key: 'closed', header: 'Closed', cell: p => (p.closed_at ? <When value={p.closed_at} tz={tz} /> : '—') },
    { key: 'hash', header: 'Close hash', cell: p => (p.close_hash
      ? <Text mono size="xs">{p.close_hash.slice(0, 12)}</Text> : '—') },
    { key: 'actions', header: 'Actions', cell: p => <div className="flex flex-wrap gap-2">
      {!p.is_closed && <Button variant="secondary" disabled={disabled || !canClose}
        icon={<Lock size={16} aria-hidden="true" />} aria-label={`Close ${p.period_key}`}
        onClick={() => void act(`/periods/${p.id}/close`, { revision: p.revision }, `${p.period_key} closed.`)}>Close</Button>}
      {p.is_closed && <Button variant="ghost" onClick={() => void verify(p)}
        aria-label={`Check ${p.period_key} for changes`}>Check</Button>}
      {p.is_closed && <Button variant="ghost" disabled={disabled || !canReopen}
        icon={<LockOpen size={16} aria-hidden="true" />} aria-label={`Reopen ${p.period_key}`}
        onClick={() => void act(`/periods/${p.id}/reopen`, { revision: p.revision }, `${p.period_key} reopened.`)}>Reopen</Button>}
    </div> },
  ];
  const lateColumns: DataColumn<LatePosting>[] = [
    { key: 'posted', header: 'Posted in', rowHeader: true, cell: r => r.posted_period_key },
    { key: 'lineage', header: 'Lineage', cell: r => <Text mono size="xs">{r.lineage}</Text> },
    { key: 'orders', header: 'Orders', cell: r => r.orders },
    { key: 'refunds', header: 'Refunds', cell: r => r.refunds },
    { key: 'fees', header: 'Fees', cell: r => r.fees },
  ];

  return <>
    <Panel title="Period close" flush footer="A closed month keeps its totals. Orders, refunds and fees that arrive
      later for it post to the earliest open month and keep their original month as lineage. Cost batches and
      expenses that would change a closed month are refused. Reopening needs the reopen permission and is audited.">
      <form className="flex flex-wrap items-end gap-3 px-4 sm:px-5" onSubmit={event => {
        event.preventDefault();
        if (month) void act('/periods', { period_key: month }, `${month} added.`).then(() => setMonth(''));
      }}>
        <Field label="Month" className="w-full max-w-xs">{p => <Input {...p} type="month" name="period_key" required
          value={month} disabled={disabled || !canClose} onChange={event => setMonth(event.target.value)} />}</Field>
        <Button type="submit" disabled={disabled || !canClose} icon={<Plus size={16} aria-hidden="true" />}>Add month</Button>
      </form>
      {check && <Notice tone={check.drift ? 'warning' : 'info'} className="mx-4 mt-3 sm:mx-5">{check.drift
        ? `${check.period_key} no longer matches its close hash (${check.code}). Reopen it or reverse the change.`
        : `${check.period_key} still matches its close hash.`}</Notice>}
      <DataTable caption="Months and their close status" columns={columns} rows={periods} rowKey={p => p.id}
        className="mt-4" loading={loading && !periods.length} empty={{ title: 'No months added yet' }} />
    </Panel>
    <Panel title="Late postings" flush>
      <DataTable caption="Facts posted to an open month after their own month was closed" columns={lateColumns}
        rows={late} rowKey={r => `${r.posted_period_key}:${r.original_period_key}`}
        empty={{ title: 'No late postings' }} />
    </Panel>
  </>;
}
