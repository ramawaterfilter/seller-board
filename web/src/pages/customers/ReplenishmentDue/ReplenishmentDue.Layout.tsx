import { useState, type FormEvent } from 'react';
import { Download, Plus } from 'lucide-react';
import { Badge, Button, Input, Select, Text } from '../../../components/atoms';
import { ConfirmDelete, Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { percent } from '../../../utils/format';
import { download } from '../../../utils/xlsx';
import type { CycleProduct, DueBuyer, Replenishment, ReplenishmentDueProps } from './ReplenishmentDue.Types';

/* Replenishment due (WP-14, SCR-132): per-product repurchase cycles and the buyers who fall due.
   Buyers are pseudonyms; nothing is sent to them from here. */
const EMPTY = { variant_id: '', cycle_days: '', grace_days: '14' };
const DUE: DataColumn<DueBuyer>[] = [
  { key: 'buyer', header: 'Buyer', rowHeader: true, cell: d => d.buyer },
  { key: 'product', header: 'Product', cell: d => <Text size="xs" mono>{d.sku}</Text> },
  { key: 'last', header: 'Last purchase', cell: d => d.last_purchase },
  { key: 'due', header: 'Due', cell: d => d.due_date },
  { key: 'status', header: 'Status', cell: d => (d.status === 'overdue' ? <Badge tone="warning" label={`Overdue ${-d.days} days`} />
    : <Badge tone="info" label={d.days === 0 ? 'Due today' : `Due in ${d.days} days`} />) },
];

export function ReplenishmentDue({ workspace, csrf, preview, readOnly, onSessionExpired }: ReplenishmentDueProps) {
  const { filter } = useReportFilter();
  const [horizon, setHorizon] = useState('30');
  const body = useApiGet<Replenishment>(preview || !workspace ? null
    : profitPath('replenishment', filter, { horizon }).replace('/profit/', '/customers/'), workspace, onSessionExpired);
  const products = useApiGet<{ items: { variant_id: string; sku: string; title: string }[] }>(
    preview || !workspace || readOnly ? null : '/products', workspace, onSessionExpired);
  const [draft, setDraft] = useState(EMPTY);
  const { busy, error, run } = useRunner(onSessionExpired, body.retry);
  if (preview) return <Panel title="Replenishment due"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load customer economics" /></Panel>;
  const data = body.data;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await send('POST', '/customers/replenishment-cycles', workspace, csrf,
        { variant_id: draft.variant_id, cycle_days: Number(draft.cycle_days), grace_days: Number(draft.grace_days) });
      setDraft(EMPTY);
    });
  }
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `replenishment-due-${data.as_of}`, 'Replenishment due', [
      ['Buyer', 'Market', 'SKU', 'Product', 'Last purchase', 'Due date', 'Status', 'Days'],
      ...data.due.map(d => [d.buyer, d.market, d.sku, d.title, d.last_purchase, d.due_date, d.status, d.days])]);
  }
  const used = new Set(data?.cycles.map(c => c.variant_id));
  const cycles: DataColumn<CycleProduct>[] = [
    { key: 'product', header: 'Product', rowHeader: true, cell: p => <>{p.title}<Text block tone="muted" size="xs" mono>{p.sku}</Text></> },
    { key: 'cycle', header: 'Cycle', align: 'right', cell: p => `${p.cycle_days} days` },
    { key: 'grace', header: 'Grace', align: 'right', cell: p => `${p.grace_days} days` },
    { key: 'due', header: 'Purchases fallen due', align: 'right', cell: p => p.buyers_due },
    { key: 'repurchased', header: 'Repurchased in time', align: 'right', cell: p => p.repurchased },
    { key: 'rate', header: 'Repurchase rate', align: 'right', cell: p => percent(p.repurchase_rate) },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: p => {
      const c = data?.cycles.find(x => x.variant_id === p.variant_id);
      return !readOnly && c && <ConfirmDelete name={`cycle for ${p.sku}`} busy={busy}
        onConfirm={() => void run(() => send('DELETE', `/customers/replenishment-cycles/${c.id}?revision=${c.revision}`, workspace, csrf))} />;
    } },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change cycle settings</Notice>}
    {(error || body.error) && <ErrorState message={error || body.error!} retry={body.error ? body.retry : undefined} />}
    {!readOnly && <Panel title="Add replenishment cycle" onSubmit={submit}
      footer="Next purchase falls due at last purchase + cycle days; a purchase within cycle + grace counts as a repurchase.">
      <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Product" className="sm:col-span-2">{c => <Select {...c} required value={draft.variant_id}
          onChange={e => setDraft({ ...draft, variant_id: e.target.value })}><option value="">Choose a product</option>
          {(products.data?.items ?? []).filter(p => !used.has(p.variant_id)).map(p =>
            <option key={p.variant_id} value={p.variant_id}>{p.sku} · {p.title}</option>)}</Select>}</Field>
        <Field label="Cycle days">{c => <Input {...c} required inputMode="numeric" pattern="^\d{1,4}$"
          value={draft.cycle_days} onChange={e => setDraft({ ...draft, cycle_days: e.target.value.trim() })} />}</Field>
        <Field label="Grace days">{c => <Input {...c} required inputMode="numeric" pattern="^\d{1,3}$"
          value={draft.grace_days} onChange={e => setDraft({ ...draft, grace_days: e.target.value.trim() })} />}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add cycle</Button></div>
      </div>
    </Panel>}
    {(data || body.loading) && <Panel title="Cycles and repurchase" flush>
      <DataTable caption="Replenishment cycles and repurchase rates" columns={cycles} rows={data?.products ?? []} rowKey={p => p.variant_id}
        loading={body.loading && !data}
        empty={{ title: 'No cycles configured', detail: 'Add a cycle for consumables such as cartridges or candles to see who is due' }} />
    </Panel>}
    {data && data.products.length > 0 && <Panel title="Due list" flush
      actions={<>
        <Field label="Due within">{c => <Select {...c} value={horizon} onChange={e => setHorizon(e.target.value)}>
          {['7', '14', '30', '60', '90'].map(d => <option key={d} value={d}>{d} days</option>)}</Select>}</Field>
        <div className="flex gap-2">{(['csv', 'xlsx'] as const).map(k => <Button key={k} variant="secondary" disabled={!data.due.length}
          icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs(k)}>{k.toUpperCase()}</Button>)}</div>
      </>}
      footer={data.due.length > 500 && `Showing 500 of ${data.due.length}; exports include all.`}>
      <DataTable caption={`Buyers due for replenishment as of ${data.as_of}`} columns={DUE} rows={data.due.slice(0, 500)}
        rowKey={d => `${d.buyer}-${d.sku}`} empty={{ title: 'Nobody is due', detail: 'No buyer reaches a cycle within this horizon' }} />
    </Panel>}
  </div>;
}
