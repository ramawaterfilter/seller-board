// SCR-101 Periods (REQ-174, F-D09; CALC-024, GV-025): finance closes each store's months separately
// (owner decision 2026-12-17); a closed month keeps its totals, late facts and restated orders post
// their difference to the store's earliest open month with ORIGINAL:<month> lineage.
import { useCallback, useEffect, useState } from 'react';
import { Lock, LockOpen, Plus } from 'lucide-react';
import { api } from '../../../../../services/http';
import { Badge, Button, Input, Select, Text, When } from '../../../../../components/atoms';
import { Field, Notice, Panel } from '../../../../../components/molecules';
import { DataTable, type DataColumn } from '../../../../../components/organisms';
import type { Drift, LatePosting, Period, PeriodsTabProps } from './PeriodsTab.Types';

const label = (p: Period) => `${p.period_key} ${p.store_name ?? 'all stores'}`;

export function PeriodsTab({ workspace, tz, stores, write, fail, canClose, canReopen, disabled }: PeriodsTabProps) {
  const [periods, setPeriods] = useState<Period[]>([]);
  const [late, setLate] = useState<LatePosting[]>([]);
  const [month, setMonth] = useState('');
  const [store, setStore] = useState('');      // filter; '' = every store
  const [target, setTarget] = useState('');    // store of the month being added
  const [check, setCheck] = useState<Drift | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const query = store ? `?store=${encodeURIComponent(store)}` : '';
      const body = await api<{ periods: Period[]; late_postings: LatePosting[] }>(`/periods${query}`,
        { headers: { 'X-Workspace-Id': workspace }, signal });
      if (signal?.aborted) return;  // a newer store filter / unmount: drop the stale answer
      setPeriods(body.periods); setLate(body.late_postings);
    } catch (err) { if (!signal?.aborted) fail(err, 'Could not load the periods.'); }
    finally { if (!signal?.aborted) setLoading(false); }
  }, [workspace, store, fail]);
  useEffect(() => { const abort = new AbortController(); void load(abort.signal); return () => abort.abort(); }, [load]);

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
    { key: 'store', header: 'Store', cell: p => p.store_name ?? 'All stores (earlier workspace close)' },
    { key: 'status', header: 'Status', cell: p => <Badge tone={p.is_closed ? 'neutral' : 'success'}
      label={p.is_closed ? 'Closed' : 'Open'} /> },
    { key: 'closed', header: 'Closed', cell: p => (p.closed_at ? <When value={p.closed_at} tz={tz} /> : '—') },
    { key: 'hash', header: 'Close hash', cell: p => (p.close_hash
      ? <Text mono size="xs">{p.close_hash.slice(0, 12)}</Text> : '—') },
    { key: 'actions', header: 'Actions', cell: p => <div className="flex flex-wrap gap-2">
      {!p.is_closed && <Button variant="secondary" disabled={disabled || !canClose}
        icon={<Lock size={16} aria-hidden="true" />} aria-label={`Close ${label(p)}`}
        onClick={() => void act(`/periods/${p.id}/close`, { revision: p.revision }, `${label(p)} closed.`)}>Close</Button>}
      {p.is_closed && <Button variant="ghost" onClick={() => void verify(p)}
        aria-label={`Check ${label(p)} for changes`}>Check</Button>}
      {p.is_closed && <Button variant="ghost" disabled={disabled || !canReopen}
        icon={<LockOpen size={16} aria-hidden="true" />} aria-label={`Reopen ${label(p)}`}
        onClick={() => void act(`/periods/${p.id}/reopen`, { revision: p.revision }, `${label(p)} reopened.`)}>Reopen</Button>}
    </div> },
  ];
  const lateColumns: DataColumn<LatePosting>[] = [
    { key: 'posted', header: 'Posted in', rowHeader: true, cell: r => r.posted_period_key },
    { key: 'store', header: 'Store', cell: r => r.store_name },
    { key: 'lineage', header: 'Lineage', cell: r => <Text mono size="xs">{r.lineage}</Text> },
    { key: 'orders', header: 'Orders', cell: r => r.orders },
    { key: 'restatements', header: 'Restated orders', cell: r => r.restatements },
    { key: 'refunds', header: 'Refunds', cell: r => r.refunds },
    { key: 'fees', header: 'Fees', cell: r => r.fees },
  ];

  return <>
    <Panel title="Period close" flush footer="Each store's months close separately, in the store's timezone. A
      closed month keeps its totals. Orders, refunds and fees that arrive later for it, and the difference of an
      order restated later, post to the store's earliest open month and keep their original month as lineage. Cost
      batches, expenses and settings (profiles, fee rules, order rules, fee classes, exchange rates) that would
      change a closed month are refused. Only a store's latest closed month can be reopened; reopening needs the
      reopen permission and is audited.">
      <form className="flex flex-wrap items-end gap-3 px-4 sm:px-5" onSubmit={event => {
        event.preventDefault();
        if (month && target) {
          void act('/periods', { period_key: month, store_id: target }, `${month} added.`).then(() => setMonth(''));
        }
      }}>
        <Field label="Store" className="w-full max-w-xs">{p => <Select {...p} name="store_id" required value={target}
          disabled={disabled || !canClose} onChange={event => setTarget(event.target.value)}>
          <option value="">Choose a store</option>
          {stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>}</Field>
        <Field label="Month" className="w-full max-w-xs">{p => <Input {...p} type="month" name="period_key" required
          value={month} disabled={disabled || !canClose} onChange={event => setMonth(event.target.value)} />}</Field>
        <Button type="submit" disabled={disabled || !canClose} icon={<Plus size={16} aria-hidden="true" />}>Add month</Button>
        <Field label="Show store" className="w-full max-w-xs sm:ml-auto">{p => <Select {...p} name="store_filter"
          value={store} onChange={event => { setLoading(true); setStore(event.target.value); }}>
          <option value="">All stores</option>
          {stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>}</Field>
      </form>
      {check && <Notice tone={check.drift ? 'warning' : 'info'} className="mx-4 mt-3 sm:mx-5">{check.drift
        ? `${check.period_key} ${check.store_name ?? ''} no longer matches its close hash (${check.code}). Reopen it or reverse the change.`
        : `${check.period_key} ${check.store_name ?? ''} still matches its close hash.`}</Notice>}
      <DataTable caption="Months and their close status" columns={columns} rows={periods} rowKey={p => p.id}
        className="mt-4" loading={loading && !periods.length} empty={{ title: 'No months added yet' }} />
    </Panel>
    <Panel title="Late postings" flush>
      <DataTable caption="Facts posted to an open month after their own month was closed" columns={lateColumns}
        rows={late} rowKey={r => `${r.store_id}:${r.posted_period_key}:${r.original_period_key}`}
        empty={{ title: 'No late postings' }} />
    </Panel>
  </>;
}
