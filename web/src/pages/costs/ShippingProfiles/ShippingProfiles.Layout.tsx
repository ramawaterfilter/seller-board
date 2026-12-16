import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { ApiError } from '../../../api';
import { AMOUNT_PATTERN, send } from '../../../costsApi';
import { useApiGet } from '../../../profitApi';
import { Button, Input, MoneyText, Select } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { useRunner } from '../../../hooks/useRunner';
import { ReturnProfiles } from './Parts/ReturnProfiles';
import type { Fields, ProductOption, Profile, ShippingProfilesProps, StorePolicy } from './ShippingProfiles.Types';

/* SCR-033 shipping + pick & pack profiles with the per-store mixed-order policy (CALC-020 /
   CALC-021) and return costs (CALC-077). Profiles are effective-dated: a change is a new profile
   from a later date. Every figure is an estimate until an actual (courier invoice) replaces it
   (CALC-105). Amounts go out as decimal strings. */
const CURRENCIES = ['INR', 'GBP', 'USD', 'EUR'];

// ponytail: confirm-before-delete is copied per screen (no cross-screen imports); a shared molecule replaces it.
function DeleteButton({ name, onConfirm, busy }: { name: string; onConfirm: () => void; busy: boolean }) {
  const [confirming, setConfirming] = useState(false);
  return confirming
    ? <Button variant="danger" disabled={busy} onClick={onConfirm}>Confirm delete</Button>
    : <Button variant="secondary" onClick={() => setConfirming(true)}>Delete<span className="sr-only"> {name}</span></Button>;
}

export function ShippingProfiles({ workspace, csrf, preview, readOnly, onSessionExpired, renderCourier }: ShippingProfilesProps) {
  const list = useApiGet<{ items: Profile[]; stores: StorePolicy[] }>(preview || !workspace ? null : '/fulfilment-profiles',
    workspace, onSessionExpired);
  const products = useApiGet<{ items: ProductOption[] }>(preview || !workspace ? null : '/products', workspace, onSessionExpired);
  const runner = useRunner(onSessionExpired, list.retry);
  const run = (action: () => Promise<unknown>) => runner.run(() => action().catch((err: unknown) => {
    if (err instanceof ApiError && err.status === 409) list.retry();  // stale revision: reload
    throw err;
  }));
  const { busy, error } = runner;
  const [kind, setKind] = useState<Profile['kind']>('shipping');
  const [f, setF] = useState<Fields>({ currency: 'INR' });
  const set = (p: Fields) => setF({ ...f, ...p });
  const stores = list.data?.stores ?? [];
  const storeName = (id: string | null) => (id ? stores.find(s => s.id === id)?.name ?? 'One store' : 'All stores');
  const sku = (id: string | null) => (id ? products.data?.items.find(p => p.variant_id === id)?.sku ?? 'One product' : 'All products');

  if (preview) return <Panel title="Shipping profiles"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage cost profiles." /></Panel>;

  function submit(event: FormEvent) {
    event.preventDefault();
    const firstX = f.first_x ? { first_x: Number(f.first_x), first_x_rate: f.first_x_rate } : {};
    const body = { kind, name: f.name, currency: f.currency, store_id: f.store_id || null,
      starts_on: f.starts_on, ends_on: f.ends_on || null,
      ...(kind === 'shipping' ? { cost_per_unit: f.cost_per_unit, variant_id: f.variant_id || null }
        : { per_order: f.per_order, per_item: f.per_item, ...firstX }) };
    void run(() => send('POST', '/fulfilment-profiles', workspace, csrf, body))
      .then(ok => { if (ok) setF({ currency: f.currency }); });
  }
  const amount = (key: string, label: string) => <Field label={label}>{p => <Input {...p} required inputMode="decimal"
    pattern={AMOUNT_PATTERN} value={f[key] ?? ''} onChange={e => set({ [key]: e.target.value.trim() })} />}</Field>;

  const table = (k: Profile['kind']) => {
    const title = k === 'shipping' ? 'Shipping profiles' : 'Pick & pack profiles';
    const costs: DataColumn<Profile>[] = k === 'shipping'
      ? [{ key: 'product', header: 'Product', cell: p => sku(p.variant_id) },
        { key: 'unit', header: 'Per unit', align: 'right', cell: p => <MoneyText value={p.cost_per_unit} /> }]
      : [{ key: 'order', header: 'Per order', align: 'right', cell: p => <MoneyText value={p.per_order} /> },
        { key: 'item', header: 'Per item', align: 'right', cell: p => <MoneyText value={p.per_item} /> },
        { key: 'first', header: 'First items', align: 'right',
          cell: p => (p.first_x ? <>{p.first_x} at <MoneyText value={p.first_x_rate} /></> : '—') }];
    const columns: DataColumn<Profile>[] = [
      { key: 'name', header: 'Name', rowHeader: true, cell: p => p.name },
      { key: 'store', header: 'Store', cell: p => storeName(p.store_id) },
      ...costs,
      { key: 'starts', header: 'Starts', cell: p => p.starts_on },
      { key: 'ends', header: 'Ends', cell: p => p.ends_on ?? 'Open' },
      { key: 'actions', header: <span className="sr-only">Actions</span>, cell: p => !readOnly && <DeleteButton name={p.name}
        busy={busy} onConfirm={() => void run(() => send('DELETE', `/fulfilment-profiles/${p.id}?revision=${p.revision}`,
          workspace, csrf))} /> },
    ];
    return <Panel title={title} flush>
      <DataTable caption={title} columns={columns} rows={(list.data?.items ?? []).filter(p => p.kind === k)}
        rowKey={p => p.id} loading={list.loading && !list.data} empty={{ title: `No ${title.toLowerCase()}`,
          detail: 'Without a profile this cost is left out of the P&L; once one exists, orders it does not cover show as unknown.' }} />
    </Panel>;
  };
  const policyColumns: DataColumn<StorePolicy>[] = [
    { key: 'store', header: 'Store', rowHeader: true, cell: s => s.name },
    { key: 'policy', header: 'Orders with several products', cell: s =>
      <Select aria-label={`Mixed-order shipping for ${s.name}`} value={s.shipping_policy} disabled={readOnly || busy}
        onChange={e => void run(() => send('PATCH', `/stores/${s.id}/shipping-policy`, workspace, csrf,
          { revision: s.revision, shipping_policy: e.target.value }))}>
        <option value="sum">Sum of all products</option><option value="highest">Highest product only</option></Select> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot edit costs.</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <Panel title="Add profile" footer="A product profile beats the general one; the latest start date wins.
      To change a cost, add a profile from the new date and end the old one.">
      <form aria-label="Add profile" onSubmit={submit} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Type">{p => <Select {...p} value={kind} onChange={e => setKind(e.target.value as Profile['kind'])}>
          <option value="shipping">Shipping</option><option value="pick_pack">Pick &amp; pack</option></Select>}</Field>
        <Field label="Name" className="sm:col-span-2">{p => <Input {...p} required maxLength={120} value={f.name ?? ''}
          onChange={e => set({ name: e.target.value })} />}</Field>
        <Field label="Store">{p => <Select {...p} value={f.store_id ?? ''} onChange={e => set({ store_id: e.target.value })}>
          <option value="">All stores</option>{stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
        {kind === 'shipping'
          ? <>
            <Field label="Product">{p => <Select {...p} value={f.variant_id ?? ''} onChange={e => set({ variant_id: e.target.value })}>
              <option value="">All products</option>
              {(products.data?.items ?? []).map(o => <option key={o.variant_id} value={o.variant_id}>{o.sku}</option>)}</Select>}</Field>
            {amount('cost_per_unit', 'Cost per unit')}</>
          : <>
            {amount('per_order', 'Per order')}
            {amount('per_item', 'Per item')}
            <Field label="First items (optional)">{p => <Input {...p} inputMode="numeric" pattern="^\d{1,5}$"
              value={f.first_x ?? ''} onChange={e => set({ first_x: e.target.value.trim() })} />}</Field>
            <Field label="Rate for first items">{p => <Input {...p} required={!!f.first_x} disabled={!f.first_x}
              inputMode="decimal" pattern={AMOUNT_PATTERN} value={f.first_x_rate ?? ''}
              onChange={e => set({ first_x_rate: e.target.value.trim() })} />}</Field></>}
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
    <Panel title="Mixed-order shipping" flush>
      <DataTable caption="Mixed-order shipping per store" columns={policyColumns} rows={stores} rowKey={s => s.id}
        loading={list.loading && !list.data} empty={{ title: 'No stores yet' }} />
    </Panel>
    {table('shipping')}
    {table('pick_pack')}
    <ReturnProfiles workspace={workspace} csrf={csrf} preview={preview} readOnly={readOnly}
      onSessionExpired={onSessionExpired} stores={stores} />
    {renderCourier?.(stores)}
  </div>;
}
