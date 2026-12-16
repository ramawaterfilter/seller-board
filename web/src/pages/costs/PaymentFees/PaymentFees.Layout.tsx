import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { Plus } from 'lucide-react';
import { ApiError } from '../../../api';
import { AMOUNT_PATTERN, send } from '../../../costsApi';
import { useApiGet } from '../../../profitApi';
import { Button, Input, MoneyText, Select } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { useRunner } from '../../../hooks/useRunner';
import { percent } from '../../../utils/format';
import type { Fields, PaymentFeesProps, Rule, StoreOption } from './PaymentFees.Types';

/* SCR-135 payment-fee rules per gateway (CALC-022). Rules are effective-dated estimates; the actual
   gateway fee always replaces the estimate (CALC-105). Percentages go out as fractions. */
const CURRENCIES = ['INR', 'GBP', 'USD', 'EUR'];
const METHOD_LABELS = { any: 'Any payment', prepaid: 'Prepaid', cod: 'Cash on delivery' };
const PCT_PATTERN = '^(100(\\.0{1,4})?|\\d{1,2}(\\.\\d{1,4})?)$';
const fraction = (pct: string) => new Decimal(pct || '0').dividedBy(100).toString();

// ponytail: confirm-before-delete is copied per screen (no cross-screen imports); a shared molecule replaces it.
function DeleteButton({ name, onConfirm, busy }: { name: string; onConfirm: () => void; busy: boolean }) {
  const [confirming, setConfirming] = useState(false);
  return confirming
    ? <Button variant="danger" disabled={busy} onClick={onConfirm}>Confirm delete</Button>
    : <Button variant="secondary" onClick={() => setConfirming(true)}>Delete<span className="sr-only"> {name}</span></Button>;
}

export function PaymentFees({ workspace, csrf, preview, readOnly, onSessionExpired }: PaymentFeesProps) {
  const list = useApiGet<{ items: Rule[] }>(preview || !workspace ? null : '/payment-fee-rules', workspace, onSessionExpired);
  const stores = useApiGet<{ stores: StoreOption[] }>(preview || !workspace ? null : '/stores', workspace, onSessionExpired);
  const runner = useRunner(onSessionExpired, list.retry);
  const run = (action: () => Promise<unknown>) => runner.run(() => action().catch((err: unknown) => {
    if (err instanceof ApiError && err.status === 409) list.retry();  // stale revision: reload
    throw err;
  }));
  const { busy, error } = runner;
  const empty: Fields = { currency: 'INR', payment_method: 'any', mode: 'rule' };
  const [f, setF] = useState<Fields>(empty);
  const set = (p: Fields) => setF({ ...f, ...p });
  const storeName = (id: string | null) => (id ? stores.data?.stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');

  if (preview) return <Panel title="Payment-fee rules"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage cost profiles." /></Panel>;

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = { name: f.name, store_id: f.store_id || null, payment_method: f.payment_method, mode: f.mode,
      platform_pct: fraction(f.platform_pct), gateway_pct: fraction(f.gateway_pct), fixed_fee: f.fixed_fee || '0',
      currency: f.currency, starts_on: f.starts_on, ends_on: f.ends_on || null };
    void run(() => send('POST', '/payment-fee-rules', workspace, csrf, body)).then(ok => { if (ok) setF(empty); });
  }
  const pctField = (key: string, label: string) => <Field label={label}>{p => <Input {...p} inputMode="decimal"
    pattern={PCT_PATTERN} disabled={f.mode === 'auto'} value={f[key] ?? ''}
    onChange={e => set({ [key]: e.target.value.trim() })} />}</Field>;

  const columns: DataColumn<Rule>[] = [
    { key: 'name', header: 'Name', rowHeader: true, cell: r => r.name },
    { key: 'store', header: 'Store', cell: r => storeName(r.store_id) },
    { key: 'payment', header: 'Payment', cell: r => METHOD_LABELS[r.payment_method] },
    { key: 'mode', header: 'Mode', cell: r => (r.mode === 'auto' ? 'Actual only' : 'Estimate') },
    { key: 'platform', header: 'Platform', align: 'right', cell: r => percent(r.platform_pct, 2) },
    { key: 'gateway', header: 'Gateway', align: 'right', cell: r => percent(r.gateway_pct, 2) },
    { key: 'fixed', header: 'Fixed', align: 'right', cell: r => <MoneyText value={r.fixed_fee} /> },
    { key: 'starts', header: 'Starts', cell: r => r.starts_on },
    { key: 'ends', header: 'Ends', cell: r => r.ends_on ?? 'Open' },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: r => !readOnly && <DeleteButton name={r.name}
      busy={busy} onConfirm={() => void run(() => send('DELETE', `/payment-fee-rules/${r.id}?revision=${r.revision}`,
        workspace, csrf))} /> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot edit costs.</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <Panel title="Add payment-fee rule" footer="Used only for orders without an actual gateway fee; the actual
      fee always replaces the estimate. The most specific rule (store, then payment type, then latest start) applies.">
      <form aria-label="Add payment-fee rule" onSubmit={submit} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Name" className="sm:col-span-2">{p => <Input {...p} required maxLength={120} value={f.name ?? ''}
          onChange={e => set({ name: e.target.value })} />}</Field>
        <Field label="Store">{p => <Select {...p} value={f.store_id ?? ''} onChange={e => set({ store_id: e.target.value })}>
          <option value="">All stores</option>
          {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>}</Field>
        <Field label="Payment">{p => <Select {...p} value={f.payment_method}
          onChange={e => set({ payment_method: e.target.value })}>
          {Object.entries(METHOD_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        <Field label="Mode">{p => <Select {...p} value={f.mode} onChange={e => set({ mode: e.target.value })}>
          <option value="rule">Estimate with this rule</option><option value="auto">Actual fee only</option></Select>}</Field>
        {pctField('platform_pct', 'Platform fee (%)')}
        {pctField('gateway_pct', 'Gateway fee (%)')}
        <Field label="Fixed fee per order">{p => <Input {...p} inputMode="decimal" pattern={AMOUNT_PATTERN}
          disabled={f.mode === 'auto'} value={f.fixed_fee ?? ''} onChange={e => set({ fixed_fee: e.target.value.trim() })} />}</Field>
        <Field label="Currency">{p => <Select {...p} value={f.currency} onChange={e => set({ currency: e.target.value })}>
          {CURRENCIES.map(c => <option key={c}>{c}</option>)}</Select>}</Field>
        <Field label="Starts on">{p => <Input {...p} type="date" required value={f.starts_on ?? ''}
          onChange={e => set({ starts_on: e.target.value })} />}</Field>
        <Field label="Ends on (optional)">{p => <Input {...p} type="date" value={f.ends_on ?? ''}
          min={f.starts_on || undefined} onChange={e => set({ ends_on: e.target.value })} />}</Field>
        <div className="flex items-end">
          <Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add</Button>
        </div>
      </form>
    </Panel>}
    <Panel title="Payment-fee rules" flush>
      <DataTable caption="Payment-fee rules" columns={columns} rows={list.data?.items ?? []} rowKey={r => r.id}
        loading={list.loading && !list.data} empty={{ title: 'No payment-fee rules',
          detail: 'Only actual gateway fees are counted until a rule is added.' }} />
    </Panel>
  </div>;
}
