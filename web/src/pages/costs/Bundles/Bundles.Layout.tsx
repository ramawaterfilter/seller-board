import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Button, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { BundleRow, BundlesProps, ProductOption } from './Bundles.Types';

/* Bundles and their components (SCR-024, replica M11a). The API derives the bundle cost; units are
   typed as text and sent as decimal strings. */
const UNITS = '^\\d{1,10}(\\.\\d{1,4})?$';
const STACK = 'm-0 flex list-none flex-col gap-1 p-0';
const EMPTY_PART = { variant_id: '', units: '1' };

export function Bundles(p: BundlesProps) {
  const list = useApiGet<{ items: BundleRow[] }>(p.preview || !p.workspace ? null : '/bundles', p.workspace, p.onSessionExpired);
  const products = useApiGet<{ items: ProductOption[] }>(p.preview || !p.workspace ? null : '/products', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, list.retry);
  const [bundle, setBundle] = useState('');
  const [parts, setParts] = useState([EMPTY_PART]);
  if (p.preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to manage product costs." />;

  const options = products.data?.items ?? [];
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('PUT', `/bundles/${bundle}`, p.workspace, p.csrf, { components: parts.filter(x => x.variant_id) }))
      .then(ok => { if (ok) { setBundle(''); setParts([EMPTY_PART]); } });
  }
  const setPart = (i: number, patch: Partial<typeof EMPTY_PART>) => setParts(parts.map((y, j) => (j === i ? { ...y, ...patch } : y)));

  // ponytail: one row per bundle with its components stacked in the cells (DataTable has no rowSpan).
  const columns: DataColumn<BundleRow>[] = [
    { key: 'bundle', header: 'Bundle', rowHeader: true, cell: b => <>{b.sku}<Text block tone="muted" size="xs">{b.title}</Text></> },
    { key: 'component', header: 'Component', cell: b => <ul className={STACK}>
      {b.components.map(c => <li key={c.variant_id} className="whitespace-nowrap">{c.sku} · {c.title}</li>)}</ul> },
    { key: 'units', header: 'Units per bundle', align: 'right', cell: b => <ul className={STACK}>
      {b.components.map(c => <li key={c.variant_id}>{c.units}</li>)}</ul> },
    { key: 'component-cost', header: 'Component cost today', align: 'right', cell: b => <ul className={STACK}>
      {b.components.map(c => <li key={c.variant_id}><MoneyText value={c.unit_cost} /></li>)}</ul> },
    { key: 'bundle-cost', header: 'Bundle cost today', align: 'right', cell: b => <MoneyText value={b.unit_cost} /> },
  ];

  return <div className="flex flex-col gap-4">
    {(error || list.error || products.error) && <ErrorState message={error || list.error || products.error!}
      retry={error ? undefined : () => { list.retry(); products.retry(); }} />}
    <Panel title="Bundles and components" flush footer="A bundle's cost is the sum of its components on each date their costs change; if any component has no cost, the bundle's COGS stays unknown.">
      <DataTable caption="Bundles" columns={columns} rows={list.data?.items ?? []} rowKey={b => b.variant_id}
        loading={list.loading && !list.data} empty={{ title: 'No bundles', detail: 'Map a kit or multipack to its single products.' }} />
    </Panel>
    {!p.readOnly && <Panel title="Map a bundle" footer="Saving replaces the bundle's components. Leave every component empty to unmap it.">
      <form aria-label="Map bundle" onSubmit={submit} className="flex flex-col gap-4">
        <Field label="Bundle product" className="max-w-xl">{c => <Select {...c} required value={bundle} onChange={e => setBundle(e.target.value)}>
          <option value="">Choose…</option>{options.map(o => <option key={o.variant_id} value={o.variant_id}>{o.sku} · {o.title}</option>)}</Select>}</Field>
        {parts.map((x, i) => <div key={i} className="grid max-w-xl gap-4 sm:grid-cols-3">
          <Field label={`Component ${i + 1}`} className="sm:col-span-2">{c => <Select {...c} value={x.variant_id}
            onChange={e => setPart(i, { variant_id: e.target.value })}>
            <option value="">Choose…</option>{options.filter(o => o.variant_id !== bundle).map(o =>
              <option key={o.variant_id} value={o.variant_id}>{o.sku} · {o.title}</option>)}</Select>}</Field>
          <Field label="Units">{c => <Input {...c} inputMode="decimal" pattern={UNITS} value={x.units}
            onChange={e => setPart(i, { units: e.target.value.trim() })} />}</Field>
        </div>)}
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" icon={<Plus size={16} aria-hidden="true" />} onClick={() => setParts([...parts, EMPTY_PART])}>Add component</Button>
          <Button type="submit" disabled={!bundle} loading={busy}>Save bundle</Button>
        </div>
      </form>
    </Panel>}
  </div>;
}
