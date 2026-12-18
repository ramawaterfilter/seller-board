import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Button, Input, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { useApiGet } from '../../../hooks/useApiGet';
import { useFormCurrency } from '../../../hooks/useWorkspaceDirectory';
import type { Supplier, SuppliersProps } from './Suppliers.Types';

/* Suppliers (WP-15, SCR-062): the factories and vendors purchase orders go to; lead time is
   manufacturing + shipping days. Nothing here contacts a supplier. */
const EMPTY = { name: '', currency: '', mfg_days: '', ship_days: '', payment_terms: '' };
const COLUMNS: DataColumn<Supplier>[] = [
  { key: 'supplier', header: 'Supplier', rowHeader: true, cell: s => s.name },
  { key: 'currency', header: 'Currency', cell: s => s.currency },
  { key: 'lead', header: 'Lead time', align: 'right', cell: s => `${s.mfg_days} + ${s.ship_days} days` },
  { key: 'terms', header: 'Payment terms', cell: s => <Text size="xs">{s.payment_terms ?? '—'}</Text> },
  { key: 'open', header: 'Open orders', align: 'right', cell: s => s.open_orders },
];

export function Suppliers({ workspace, csrf, preview, readOnly, onSessionExpired }: SuppliersProps) {
  const list = useApiGet<{ items: Supplier[] }>(preview || !workspace ? null : '/inventory/suppliers', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const [draft, setDraft] = useState(EMPTY);
  const currency = useFormCurrency(draft.currency, null, ['INR', 'GBP', 'USD', 'EUR', 'CNY']);
  if (preview) return <Panel title="Suppliers"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory" /></Panel>;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/inventory/suppliers', workspace, csrf, { name: draft.name, currency: currency.value,
      mfg_days: Number(draft.mfg_days || 0), ship_days: Number(draft.ship_days || 0), payment_terms: draft.payment_terms || null }))
      .then(ok => { if (ok) setDraft(EMPTY); });
  }
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change inventory</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <Panel title="Add supplier" onSubmit={submit}>
      <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Name" className="sm:col-span-2">{c => <Input {...c} required maxLength={120} value={draft.name}
          onChange={e => setDraft({ ...draft, name: e.target.value })} />}</Field>
        <Field label="Currency">{c => <Select {...c} required value={currency.value} onChange={e => setDraft({ ...draft, currency: e.target.value })}>
          {currency.options.map(cur => <option key={cur} value={cur}>{cur || 'Choose currency'}</option>)}</Select>}</Field>
        <Field label="Manufacturing days">{c => <Input {...c} inputMode="numeric" pattern="^\d{1,3}$" value={draft.mfg_days}
          onChange={e => setDraft({ ...draft, mfg_days: e.target.value.trim() })} />}</Field>
        <Field label="Shipping days">{c => <Input {...c} inputMode="numeric" pattern="^\d{1,3}$" value={draft.ship_days}
          onChange={e => setDraft({ ...draft, ship_days: e.target.value.trim() })} />}</Field>
        <Field label="Payment terms">{c => <Input {...c} maxLength={120} value={draft.payment_terms}
          onChange={e => setDraft({ ...draft, payment_terms: e.target.value })} />}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add supplier</Button></div>
      </div>
    </Panel>}
    <Panel title="Suppliers" flush>
      {(list.data || !list.error) && <DataTable caption="Suppliers" columns={COLUMNS} rows={list.data?.items ?? []} rowKey={s => s.id}
        loading={list.loading && !list.data} empty={{ title: 'No suppliers', detail: 'Add the factories and vendors you buy from' }} />}
    </Panel>
  </div>;
}
