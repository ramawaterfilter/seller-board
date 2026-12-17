import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { Plus } from 'lucide-react';
import { ApiError } from '../../../services/http';
import { AMOUNT_PATTERN } from '../../../services/costs';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useFormCurrency } from '../../../hooks/useWorkspaceDirectory';
import { percent } from '../../../utils/format';
import { Badge, Button, Checkbox, Input, MoneyText, Select } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import type { Draft, Expense, ExpensesProps, StoreRow } from './Expenses.Types';

/* Indirect expenses (SCR-030, CALC-024) and variable expense rules (SCR-031, CALC-011 /
   CALC-091). Workspace-wide indirect expenses are allocated to stores by daily sales share;
   rules flagged "show under advertising" are part of the Advertising line (CALC-079).
   Rates are typed as percentages and sent as fractions (decimal.js, no floats). */

const FREQUENCY_LABELS: Record<string, string> = {
  one_time: 'One-off', daily: 'Every day', weekly: 'Every week', monthly: 'Every month',
  monthly_amortized: 'Monthly, spread daily',
};
const BASIS_LABELS: Record<string, string> = {
  pct_of_sales: '% of sales', per_order: 'Per order', per_unit: 'Per unit', pct_ad_spend: '% of ad spend',
};
const ALL_STORES = 'All stores (allocated by sales)';
const EMPTY: Draft = { name: '', category: '', store_id: '', amount: '', currency: '', frequency: 'monthly',
  calc_basis: 'pct_of_sales', rate_pct: '', show_under_advertising: false, starts_on: '', ends_on: '' };

function toBody(kind: Expense['kind'], d: Draft, currency: string) {
  const pct = kind === 'variable' && d.calc_basis.startsWith('pct');
  return {
    name: d.name, category: d.category || null, store_id: d.store_id || null,
    starts_on: d.starts_on, ends_on: d.ends_on || null,
    amount: pct ? null : d.amount, currency: pct ? null : currency,
    ...(kind === 'indirect' ? { frequency: d.frequency }
      : { calc_basis: d.calc_basis, show_under_advertising: d.show_under_advertising,
          rate: pct ? new Decimal(d.rate_pct || '0').dividedBy(100).toString() : null }),
  };
}

function fromExpense(e: Expense): Draft {
  return { name: e.name, category: e.category ?? '', store_id: e.store_id ?? '', amount: e.amount?.amount ?? '',
    currency: e.amount?.currency ?? '', frequency: e.frequency ?? 'monthly', calc_basis: e.calc_basis ?? 'pct_of_sales',
    rate_pct: e.rate ? new Decimal(e.rate).times(100).toString() : '', show_under_advertising: e.show_under_advertising,
    starts_on: e.starts_on, ends_on: e.ends_on ?? '' };
}

export function Expenses({ kind, workspace, csrf, preview, readOnly, onSessionExpired }: ExpensesProps) {
  const list = useApiGet<{ items: Expense[] }>(preview || !workspace ? null : `/expenses?kind=${kind}`, workspace, onSessionExpired);
  const stores = useApiGet<{ stores: StoreRow[] }>(preview || !workspace ? null : '/stores', workspace, onSessionExpired);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [editing, setEditing] = useState<Expense | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const storeName = (id: string | null) => (id ? stores.data?.stores.find(s => s.id === id)?.name ?? 'One store' : ALL_STORES);
  const pct = kind === 'variable' && draft.calc_basis.startsWith('pct');
  const currency = useFormCurrency(draft.currency, draft.store_id);
  const listTitle = kind === 'indirect' ? 'Indirect expenses' : 'Variable expense rules';

  // ponytail: not useRunner, which neither reloads on 409 nor resets the form.
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); list.retry(); setDraft(EMPTY); setEditing(null); setConfirming(null); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The expense could not be saved.');
      if (err instanceof ApiError && err.status === 409) list.retry();
    } finally { setBusy(false); }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    const body = toBody(kind, draft, currency.value);
    void run(() => editing
      ? send('PATCH', `/expenses/${editing.id}`, workspace, csrf, { ...body, revision: editing.revision })
      : send('POST', '/expenses', workspace, csrf, { ...body, kind }));
  }

  if (preview) return <Panel title={listTitle}><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage expenses." /></Panel>;
  const set = (patch: Partial<Draft>) => setDraft({ ...draft, ...patch });
  const formTitle = editing ? `Edit ${editing.name}` : kind === 'indirect' ? 'Add indirect expense' : 'Add variable expense rule';

  const columns: DataColumn<Expense>[] = [
    { key: 'name', header: 'Name', rowHeader: true, cell: e => <span className="flex flex-col items-start gap-1">
      <span>{e.name}</span>{e.category && <span>{e.category}</span>}
      {e.show_under_advertising && <Badge tone="info" label="Shown under advertising" />}</span> },
    { key: 'store', header: 'Applies to', cell: e => storeName(e.store_id) },
    { key: 'amount', header: kind === 'indirect' ? 'Amount' : 'Rate / amount', align: 'right',
      cell: e => (e.rate ? percent(e.rate, 2) : <MoneyText value={e.amount} />) },
    { key: 'schedule', header: kind === 'indirect' ? 'Frequency' : 'Basis',
      cell: e => (e.frequency ? FREQUENCY_LABELS[e.frequency] : BASIS_LABELS[e.calc_basis ?? ''] ?? e.calc_basis) },
    { key: 'starts', header: 'Starts', cell: e => e.starts_on },
    { key: 'ends', header: 'Ends', cell: e => e.ends_on ?? 'Open' },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: e => !readOnly && <span className="flex flex-wrap gap-2">
      <Button variant="secondary" onClick={() => { setEditing(e); setDraft(fromExpense(e)); }}>
        Edit<span className="sr-only"> {e.name}</span></Button>
      {confirming === e.id
        ? <Button variant="danger" disabled={busy}
            onClick={() => void run(() => send('DELETE', `/expenses/${e.id}?revision=${e.revision}`, workspace, csrf))}>Confirm delete</Button>
        : <Button variant="secondary" onClick={() => setConfirming(e.id)}>Delete<span className="sr-only"> {e.name}</span></Button>}
    </span> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot edit costs</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form onSubmit={submit} aria-label={formTitle}>
      <Panel title={formTitle} footer={kind === 'indirect'
        ? 'Recognised on its schedule; “Monthly, spread daily” books amount ÷ days in month each day.'
        : 'Computed per store and day from sales, orders, units or ad spend; flagged rules count as advertising.'}>
        <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Name" className="sm:col-span-2">{p => <Input {...p} required maxLength={120} value={draft.name}
            onChange={e => set({ name: e.target.value })} />}</Field>
          <Field label="Category">{p => <Input {...p} maxLength={60} value={draft.category}
            onChange={e => set({ category: e.target.value })} />}</Field>
          <Field label="Applies to">{p => <Select {...p} value={draft.store_id} onChange={e => set({ store_id: e.target.value })}>
            <option value="">{ALL_STORES}</option>
            {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
          {kind === 'indirect'
            ? <Field label="Frequency">{p => <Select {...p} value={draft.frequency} onChange={e => set({ frequency: e.target.value })}>
                {Object.entries(FREQUENCY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
            : <Field label="Basis">{p => <Select {...p} value={draft.calc_basis} onChange={e => set({ calc_basis: e.target.value })}>
                {Object.entries(BASIS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>}
          {pct
            ? <Field label="Rate (%)">{p => <Input {...p} required inputMode="decimal" pattern="^\d{1,3}(\.\d{1,4})?$"
                value={draft.rate_pct} onChange={e => set({ rate_pct: e.target.value.trim() })} />}</Field>
            : <>
              <Field label="Amount">{p => <Input {...p} required inputMode="decimal" pattern={AMOUNT_PATTERN}
                value={draft.amount} onChange={e => set({ amount: e.target.value.trim() })} />}</Field>
              <Field label="Currency">{p => <Select {...p} required value={currency.value} onChange={e => set({ currency: e.target.value })}>
                {currency.options.map(cur => <option key={cur} value={cur}>{cur || 'Choose currency'}</option>)}</Select>}</Field></>}
          <Field label="Starts on">{p => <Input {...p} type="date" required value={draft.starts_on}
            onChange={e => set({ starts_on: e.target.value })} />}</Field>
          <Field label="Ends on (optional)">{p => <Input {...p} type="date" value={draft.ends_on} min={draft.starts_on || undefined}
            onChange={e => set({ ends_on: e.target.value })} />}</Field>
          {kind === 'variable' && <Checkbox label="Show under advertising" checked={draft.show_under_advertising}
            onChange={e => set({ show_under_advertising: e.target.checked })} />}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" loading={busy} icon={<Plus size={16} aria-hidden="true" />}>{editing ? 'Save changes' : 'Add'}</Button>
            {editing && <Button variant="secondary" onClick={() => { setEditing(null); setDraft(EMPTY); }}>Cancel</Button>}
          </div>
        </div>
      </Panel>
    </form>}
    <Panel title={listTitle} flush>
      <DataTable caption={listTitle} columns={columns} rows={list.data?.items ?? []} rowKey={e => e.id}
        loading={list.loading && !list.data}
        empty={{ title: kind === 'indirect' ? 'No indirect expenses' : 'No variable expense rules',
          detail: 'Net profit only includes expenses recorded here.' }} />
    </Panel>
  </div>;
}
