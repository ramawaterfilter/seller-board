import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { AMOUNT_PATTERN } from '../../../../../services/costs';
import { send } from '../../../../../services/http';
import { useApiGet } from '../../../../../hooks/useApiGet';
import { Button, Input, MoneyText, Select } from '../../../../../components/atoms';
import { ConfirmDelete, Field, Panel } from '../../../../../components/molecules';
import { DataTable, type DataColumn } from '../../../../../components/organisms';
import { ErrorState } from '../../../../../components/templates';
import { useRunner } from '../../../../../hooks/useRunner';
import { useFormCurrency } from '../../../../../hooks/useWorkspaceDirectory';
import { parseSurcharges } from './parseSurcharges';
import type { ReturnProfile, ReturnProfilesProps } from './ReturnProfiles.Types';

/* SCR-033 return costs with country surcharges (CALC-077), shown under the shipping profiles. */
type Fields = Record<string, string>;
const SURCHARGE_PATTERN = '^\\s*([A-Z]{2} \\d{1,14}(\\.\\d{1,4})?)(\\s*,\\s*[A-Z]{2} \\d{1,14}(\\.\\d{1,4})?)*\\s*$';

// ponytail: copy of the screen's confirm-before-delete; becomes a shared molecule when one exists.
export function ReturnProfiles({ workspace, csrf, preview, readOnly, onSessionExpired, stores }: ReturnProfilesProps) {
  const list = useApiGet<{ items: ReturnProfile[] }>(preview || !workspace ? null : '/return-cost-profiles',
    workspace, onSessionExpired);
  const runner = useRunner(onSessionExpired, list.retry);
  const { run } = runner;
  const { busy, error } = runner;
  const empty: Fields = {};
  const [f, setF] = useState<Fields>(empty);
  const set = (p: Fields) => setF({ ...f, ...p });
  const currency = useFormCurrency(f.currency ?? '', f.store_id);
  const storeName = (id: string | null) => (id ? stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = { name: f.name, store_id: f.store_id || null, currency: currency.value, starts_on: f.starts_on,
      ends_on: f.ends_on || null, return_ship_per_item: f.return_ship_per_item || '0',
      proc_per_package: f.proc_per_package || '0', proc_per_item: f.proc_per_item || '0',
      surcharges: parseSurcharges(f.surcharges ?? '') };
    void run(() => send('POST', '/return-cost-profiles', workspace, csrf, body)).then(ok => { if (ok) setF(empty); });
  }
  const amountField = (key: string, label: string) => <Field label={label}>{p =>
    <Input {...p} inputMode="decimal" pattern={AMOUNT_PATTERN} value={f[key] ?? ''}
      onChange={e => set({ [key]: e.target.value.trim() })} />}</Field>;

  const columns: DataColumn<ReturnProfile>[] = [
    { key: 'name', header: 'Name', rowHeader: true, cell: p => p.name },
    { key: 'store', header: 'Store', cell: p => storeName(p.store_id) },
    { key: 'ship', header: 'Shipping / item', align: 'right', cell: p => <MoneyText value={p.return_ship_per_item} /> },
    { key: 'package', header: 'Per package', align: 'right', cell: p => <MoneyText value={p.proc_per_package} /> },
    { key: 'item', header: 'Per item', align: 'right', cell: p => <MoneyText value={p.proc_per_item} /> },
    { key: 'surcharges', header: 'Surcharges', cell: p => (p.surcharges.length ? p.surcharges.map(s =>
      <span key={s.country} className="block">{s.country} <MoneyText value={s.amount} /></span>) : '—') },
    { key: 'starts', header: 'Starts', cell: p => p.starts_on },
    { key: 'ends', header: 'Ends', cell: p => p.ends_on ?? 'Open' },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: p => !readOnly && <ConfirmDelete name={p.name}
      busy={busy} onConfirm={() => void run(() => send('DELETE', `/return-cost-profiles/${p.id}?revision=${p.revision}`,
        workspace, csrf))} /> },
  ];

  return <>
    {error && <ErrorState message={error} />}
    {list.error && <ErrorState message={list.error} retry={list.retry} />}
    {!readOnly && <Panel title="Add return cost profile" footer="Charged per physical return (refunds with returned items);
      the surcharge applies once per returned order by its destination country. RTO orders get the return shipping only.">
      <form aria-label="Add return cost profile" onSubmit={submit} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Name" className="sm:col-span-2">{p => <Input {...p} required maxLength={120} value={f.name ?? ''}
          onChange={e => set({ name: e.target.value })} />}</Field>
        <Field label="Store">{p => <Select {...p} value={f.store_id ?? ''} onChange={e => set({ store_id: e.target.value })}>
          <option value="">All stores</option>{stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
        {amountField('return_ship_per_item', 'Return shipping per item')}
        {amountField('proc_per_package', 'Processing per package')}
        {amountField('proc_per_item', 'Processing per item')}
        <Field label="Currency">{p => <Select {...p} required value={currency.value} onChange={e => set({ currency: e.target.value })}>
          {currency.options.map(cur => <option key={cur} value={cur}>{cur || 'Choose currency'}</option>)}</Select>}</Field>
        <Field label="Country surcharges (optional)" className="sm:col-span-2">{p => <Input {...p} placeholder="DE 150, FR 90"
          pattern={SURCHARGE_PATTERN} value={f.surcharges ?? ''}
          onChange={e => set({ surcharges: e.target.value.toUpperCase() })} />}</Field>
        <Field label="Starts on">{p => <Input {...p} type="date" required value={f.starts_on ?? ''}
          onChange={e => set({ starts_on: e.target.value })} />}</Field>
        <Field label="Ends on (optional)">{p => <Input {...p} type="date" value={f.ends_on ?? ''}
          min={f.starts_on || undefined} onChange={e => set({ ends_on: e.target.value })} />}</Field>
        <div className="flex items-end">
          <Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add</Button>
        </div>
      </form>
    </Panel>}
    <Panel title="Return cost profiles" flush>
      <DataTable caption="Return cost profiles" columns={columns} rows={list.data?.items ?? []} rowKey={p => p.id}
        loading={list.loading && !list.data} empty={{ title: 'No return cost profiles',
          detail: 'Without a profile return costs are left out of the P&L; once one exists, uncovered returns show as unknown.' }} />
    </Panel>
  </>;
}
