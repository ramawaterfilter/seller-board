import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { ApiError } from '../../../api';
import { send } from '../../../costsApi';
import { useApiGet } from '../../../profitApi';
import { Button, Checkbox, Input, Select } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { useRunner } from '../../../hooks/useRunner';
import type { InclusionRule, Observed, OrderRulesProps, StoreOption } from './OrderRules.Types';

/* SCR-136 order inclusion rules (CALC-090) and RTO handling (CALC-104). Matching orders leave
   Sales, tax, COGS and the order count; their costs stay unless "keep costs" is off. RTO
   rules always keep costs and add the return leg from the return cost profile. */
const TYPE_LABELS = { status: 'Order status', channel: 'Sales channel', tag: 'Order tag' };

// ponytail: confirm-before-delete is copied per screen (no cross-screen imports); a shared molecule replaces it.
function DeleteButton({ name, onConfirm, busy }: { name: string; onConfirm: () => void; busy: boolean }) {
  const [confirming, setConfirming] = useState(false);
  return confirming
    ? <Button variant="danger" disabled={busy} onClick={onConfirm}>Confirm delete</Button>
    : <Button variant="secondary" onClick={() => setConfirming(true)}>Delete<span className="sr-only"> {name}</span></Button>;
}

export function OrderRules({ workspace, csrf, preview, readOnly, onSessionExpired }: OrderRulesProps) {
  const list = useApiGet<{ items: InclusionRule[]; observed: Observed }>(
    preview || !workspace ? null : '/order-inclusion-rules', workspace, onSessionExpired);
  const stores = useApiGet<{ stores: StoreOption[] }>(preview || !workspace ? null : '/stores', workspace, onSessionExpired);
  const runner = useRunner(onSessionExpired, list.retry);
  const run = (action: () => Promise<unknown>) => runner.run(() => action().catch((err: unknown) => {
    if (err instanceof ApiError && err.status === 409) list.retry();  // stale revision: reload
    throw err;
  }));
  const { busy, error } = runner;
  const empty = { rule_type: 'tag' as InclusionRule['rule_type'], value: '', store_id: '', retain_costs: true, treat_as_rto: false };
  const [f, setF] = useState(empty);
  const observed = list.data?.observed;
  const suggestions = f.rule_type === 'status' ? observed?.statuses : f.rule_type === 'channel' ? observed?.channels : observed?.tags;
  const storeName = (id: string | null) => (id ? stores.data?.stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');

  if (preview) return <Panel title="Order rules"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage cost profiles." /></Panel>;

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(() => send('POST', '/order-inclusion-rules', workspace, csrf, { ...f, store_id: f.store_id || null }))
      .then(ok => { if (ok) setF(empty); });
  }

  const columns: DataColumn<InclusionRule>[] = [
    { key: 'type', header: 'Match on', cell: r => TYPE_LABELS[r.rule_type] },
    { key: 'value', header: 'Value', rowHeader: true, cell: r => r.value },
    { key: 'store', header: 'Store', cell: r => storeName(r.store_id) },
    { key: 'costs', header: 'Costs', cell: r => <Checkbox checked={r.retain_costs} disabled={readOnly || busy || r.treat_as_rto}
      onChange={e => void run(() => send('PATCH', `/order-inclusion-rules/${r.id}`, workspace, csrf,
        { revision: r.revision, retain_costs: e.target.checked }))}
      label={<>{r.retain_costs ? 'Kept' : 'Dropped'}<span className="sr-only"> for {r.value}</span></>} /> },
    { key: 'rto', header: 'RTO', cell: r => (r.treat_as_rto ? 'Yes' : 'No') },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: r => !readOnly && <DeleteButton name={r.value}
      busy={busy} onConfirm={() => void run(() => send('DELETE', `/order-inclusion-rules/${r.id}?revision=${r.revision}`,
        workspace, csrf))} /> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot edit costs.</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <Panel title="Exclude orders" footer="Rules apply to every report at once; orders stay in the ledger and
      come back when a rule is removed. Suggestions list the statuses, channels and tags seen in the last year.">
      <form aria-label="Add exclusion rule" onSubmit={submit} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Match on">{p => <Select {...p} value={f.rule_type}
          onChange={e => setF({ ...f, rule_type: e.target.value as InclusionRule['rule_type'], value: '' })}>
          {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        <Field label="Value" className="sm:col-span-2">{p => <>
          <Input {...p} required maxLength={120} list="observed-values" value={f.value}
            onChange={e => setF({ ...f, value: e.target.value })} />
          <datalist id="observed-values">{(suggestions ?? []).map(v => <option key={v} value={v} />)}</datalist></>}</Field>
        <Field label="Store">{p => <Select {...p} value={f.store_id} onChange={e => setF({ ...f, store_id: e.target.value })}>
          <option value="">All stores</option>
          {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>}</Field>
        <div className="flex flex-col sm:col-span-2">
          <Checkbox label="Returned to origin (RTO)" checked={f.treat_as_rto}
            onChange={e => setF({ ...f, treat_as_rto: e.target.checked, retain_costs: e.target.checked || f.retain_costs })} />
          <Checkbox label="Keep shipping, payment and other costs" checked={f.retain_costs} disabled={f.treat_as_rto}
            onChange={e => setF({ ...f, retain_costs: e.target.checked })} />
        </div>
        <div className="flex items-end">
          <Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add rule</Button>
        </div>
      </form>
    </Panel>}
    <Panel title="Exclusion rules" flush>
      <DataTable caption="Exclusion rules" columns={columns} rows={list.data?.items ?? []} rowKey={r => r.id}
        loading={list.loading && !list.data} empty={{ title: 'Every order is included',
          detail: 'Add a rule to leave cancelled, test or RTO orders out of sales.' }} />
    </Panel>
  </div>;
}
