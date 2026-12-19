import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Input, MoneyText, Select, Text, type BadgeTone } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { AMOUNT_PATTERN } from '../../../services/costs';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { useApiGet } from '../../../hooks/useApiGet';
import { percent } from '../../../utils/format';
import type { Po, PurchaseOrdersProps, Supplier, Warehouse } from './PurchaseOrders.Types';

/* Purchase orders (WP-15, SCR-061): draft -> ordered -> shipped -> received -> closed. Every change
   carries the order's revision. Nothing here contacts a supplier. */
const STATUS: Record<string, [string, BadgeTone]> = {
  draft: ['Draft', 'neutral'], ordered: ['Ordered', 'info'], shipped: ['Shipped', 'info'], received: ['Received', 'warning'],
  closed: ['Closed', 'success'], cancelled: ['Cancelled', 'neutral'],
};
const status = (s: string): [string, BadgeTone] => STATUS[s] ?? [s, 'neutral'];
const EMPTY = { supplier_id: '', warehouse_id: '', currency: '', freight: '', expected_on: '', variant_id: '', qty: '', unit_price: '' };

export function PurchaseOrders({ workspace, csrf, preview, readOnly, onSessionExpired }: PurchaseOrdersProps) {
  const list = useApiGet<{ items: Po[] }>(preview || !workspace ? null : '/inventory/purchase-orders', workspace, onSessionExpired);
  const suppliers = useApiGet<{ items: Supplier[] }>(preview || !workspace || readOnly ? null : '/inventory/suppliers', workspace, onSessionExpired);
  const warehouses = useApiGet<{ items: Warehouse[] }>(preview || !workspace || readOnly ? null : '/inventory/warehouses', workspace, onSessionExpired);
  const products = useApiGet<{ items: { variant_id: string; sku: string }[] }>(preview || !workspace || readOnly ? null : '/products', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const [draft, setDraft] = useState(EMPTY);
  const [receipts, setReceipts] = useState<Record<string, string>>({});
  const [cancelling, setCancelling] = useState('');
  if (preview) return <Panel title="Purchase orders"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory" /></Panel>;
  const set = (p: Partial<typeof draft>) => setDraft({ ...draft, ...p });
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/inventory/purchase-orders', workspace, csrf, {
      supplier_id: draft.supplier_id, warehouse_id: draft.warehouse_id, currency: draft.currency,
      freight: draft.freight || '0', expected_on: draft.expected_on || null,
      lines: [{ variant_id: draft.variant_id, qty: Number(draft.qty), unit_price: draft.unit_price }] }))
      .then(ok => { if (ok) setDraft(EMPTY); });
  }
  const patch = (po: Po, status: string) => void run(() =>
    send('PATCH', `/inventory/purchase-orders/${po.id}`, workspace, csrf, { revision: po.revision, status }));
  const receive = (po: Po) => void run(() => send('POST', `/inventory/purchase-orders/${po.id}/receive`, workspace, csrf, {
    revision: po.revision, lines: po.lines.filter(l => Number(receipts[l.id]) > 0).map(l => ({ line_id: l.id, qty: Number(receipts[l.id]) })) }))
    .then(ok => { if (ok) setReceipts({}); });
  const closeOrder = (po: Po) => void run(() => send('POST', `/inventory/purchase-orders/${po.id}/close`, workspace, csrf, { revision: po.revision }));
  const receiving = (po: Po) => ['shipped', 'received'].includes(po.status);

  const columns: DataColumn<Po>[] = [
    { key: 'order', header: 'Order', rowHeader: true, cell: po => <>{po.number}
      {po.expected_on && <Text block tone="muted" size="xs">Expected {po.expected_on}</Text>}</> },
    { key: 'where', header: 'Supplier · warehouse', cell: po => <Text size="xs">{po.supplier}<Text block size="xs">{po.warehouse}</Text></Text> },
    { key: 'lines', header: 'Lines', cell: po => <div className="flex flex-col gap-1">{po.lines.map(l => <div key={l.id} className="flex flex-wrap items-center gap-2">
      <Text size="xs">{l.sku} × {l.qty}
        {po.status !== 'draft' && po.status !== 'ordered' && ` · received ${l.received_qty}/${l.shipped_qty}`}</Text>
      {!readOnly && receiving(po) && <div className="w-24"><Input aria-label={`Receive ${l.sku} on ${po.number}`}
        inputMode="numeric" pattern="^\d{1,7}$" value={receipts[l.id] ?? ''}
        onChange={e => setReceipts({ ...receipts, [l.id]: e.target.value.trim() })} /></div>}</div>)}</div> },
    { key: 'value', header: 'Value', align: 'right', cell: po => <><MoneyText value={po.value} />
      <Text block tone="muted" size="xs">+ freight <MoneyText value={po.freight} /></Text></> },
    { key: 'status', header: 'Status', cell: po => <>
      <Badge tone={status(po.status)[1]} label={status(po.status)[0]} />
      {po.pct_received && <Text block tone="muted" size="xs">{percent(po.pct_received, 0)} received</Text>}</> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: po => !readOnly && <div className="flex flex-wrap gap-2">
      {po.status === 'draft' && <Button variant="secondary" disabled={busy} onClick={() => patch(po, 'ordered')}>Mark ordered</Button>}
      {po.status === 'ordered' && <Button variant="secondary" disabled={busy} onClick={() => patch(po, 'shipped')}>Mark shipped</Button>}
      {receiving(po) && <>
        <Button variant="secondary" disabled={busy || !po.lines.some(l => Number(receipts[l.id]) > 0)}
          onClick={() => receive(po)} aria-label={`Receive ${po.number}`}>Receive</Button>
        <Button variant="secondary" disabled={busy || po.received_units === 0}
          onClick={() => closeOrder(po)} aria-label={`Close ${po.number}`}>Close</Button></>}
      {['draft', 'ordered'].includes(po.status) && (cancelling === po.id ? <>
        <Button variant="danger" loading={busy} onClick={() => { setCancelling(''); patch(po, 'cancelled'); }}
          aria-label={`Confirm cancel ${po.number}`}>Confirm cancel</Button>
        <Button variant="ghost" disabled={busy} onClick={() => setCancelling('')}>Keep order</Button></>
        : <Button variant="ghost" disabled={busy} onClick={() => setCancelling(po.id)} aria-label={`Cancel order ${po.number}`}>Cancel order</Button>)}
    </div> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change inventory</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <Panel title="New purchase order" onSubmit={submit}
      footer="Draft → ordered → shipped → received → closed. Closing turns received units into COGS batches at landed cost (unit price + freight per unit).">
      <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Supplier">{c => <Select {...c} required value={draft.supplier_id} onChange={e => {
          const s = suppliers.data?.items.find(x => x.id === e.target.value); set({ supplier_id: e.target.value, currency: s?.currency ?? draft.currency });
        }}><option value="">Choose…</option>{(suppliers.data?.items ?? []).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
        <Field label="Deliver to">{c => <Select {...c} required value={draft.warehouse_id} onChange={e => set({ warehouse_id: e.target.value })}>
          <option value="">Choose…</option>{(warehouses.data?.items ?? []).map(w => <option key={w.id} value={w.id}>{w.code}</option>)}</Select>}</Field>
        <Field label="Product">{c => <Select {...c} required value={draft.variant_id} onChange={e => set({ variant_id: e.target.value })}>
          <option value="">Choose…</option>{(products.data?.items ?? []).map(p => <option key={p.variant_id} value={p.variant_id}>{p.sku}</option>)}</Select>}</Field>
        <Field label="Quantity">{c => <Input {...c} required inputMode="numeric" pattern="^\d{1,7}$" value={draft.qty}
          onChange={e => set({ qty: e.target.value.trim() })} />}</Field>
        <Field label={draft.currency ? `Unit price (${draft.currency})` : 'Unit price'}>{c => <Input {...c} required inputMode="decimal" pattern={AMOUNT_PATTERN}
          value={draft.unit_price} onChange={e => set({ unit_price: e.target.value.trim() })} />}</Field>
        <Field label={draft.currency ? `Freight (${draft.currency})` : 'Freight'}>{c => <Input {...c} inputMode="decimal" pattern={AMOUNT_PATTERN} value={draft.freight}
          onChange={e => set({ freight: e.target.value.trim() })} />}</Field>
        <Field label="Expected on">{c => <Input {...c} type="date" value={draft.expected_on} onChange={e => set({ expected_on: e.target.value })} />}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Create draft</Button></div>
      </div>
    </Panel>}
    <Panel title="Purchase orders" flush>
      {(list.data || !list.error) && <DataTable caption="Purchase orders" columns={columns} rows={list.data?.items ?? []} rowKey={po => po.id}
        loading={list.loading && !list.data}
        empty={{ title: 'No purchase orders', detail: "Create a draft from the planner's reorder quantities" }} />}
    </Panel>
  </div>;
}
