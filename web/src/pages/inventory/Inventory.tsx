import { useState, type FormEvent, type ReactNode } from 'react';
import Decimal from 'decimal.js';
import { Download, Plus, Settings2, TriangleAlert } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { AMOUNT_PATTERN, send } from '../../costsApi';
import { profitPath, useApiGet, type MoneyValue } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { download, type XlsxCell } from '../../xlsx';
import { MoneyText } from '../../components/atoms/Money';
import { percent } from '../../utils/format';

/* Inventory (WP-15): planner (SCR-060), purchase orders (SCR-061), suppliers (SCR-062),
   inbound (SCR-063), stock history & reconciliation (SCR-064), product settings (SCR-137).
   Units are whole numbers; velocity, cover and money come from /api/v1/inventory as
   decimal strings; missing cost or price stays "—". Nothing here contacts a supplier. */
interface Props { workspace: string; preview: boolean; onSessionExpired: () => void }
interface WriteProps extends Props { csrf: string; readOnly: boolean }
interface PlanRow {
  warehouse_id: string; warehouse: string; variant_id: string; sku: string; title: string; as_of: string;
  available: number; reserved: number; damaged: number; incoming: number; ordered: number;
  velocity: string | null; days_of_cover: string | null; days_until_next_order: string | null;
  lead_days: number; target_days: number; reorder_qty: number; status: string; supplier: string | null;
  unit_cost: MoneyValue | null; stock_value: MoneyValue | null; potential_profit: MoneyValue | null;
  funds_needed: MoneyValue | null; profit_at_risk: MoneyValue | null; oos_days_90: number;
  missed_profit: MoneyValue | null; profit_forecast_30: MoneyValue | null; flags: string[];
}
interface Warehouse { id: string; code: string; name: string; kind: string; locations: string[] }
interface Planner { currency: string; as_of: string; warehouses: Warehouse[]; items: PlanRow[];
  totals: { stock_value: MoneyValue; funds_needed: MoneyValue; missed_profit: MoneyValue; reorder_now: number; unknown_value: number } }
interface PoLine { id: string; variant_id: string; sku: string; title: string; qty: number; unit_price: MoneyValue;
  shipped_qty: number; received_qty: number; discrepancy: number | null }
interface Po { id: string; number: string; supplier: string; supplier_id: string; warehouse: string; status: string;
  currency: string; freight: MoneyValue; ordered_on: string | null; expected_on: string | null; revision: number;
  lines: PoLine[]; value: MoneyValue; units: number; shipped_units: number; received_units: number; pct_received: string | null }
interface Supplier { id: string; name: string; currency: string; mfg_days: number; ship_days: number;
  payment_terms: string | null; notes: string | null; revision: number; open_orders: number }

const STATUS: Record<string, [string, 'warning' | 'success' | 'neutral' | 'danger']> = {
  REORDER_NOW: ['Reorder now', 'danger'], REORDER_SOON: ['Reorder soon', 'warning'], OK: ['OK', 'success'],
  NO_SALES: ['No recent sales', 'neutral'],
};
const fixed = (v: string | null, dp = 1) => (v === null ? '—'
  : new Decimal(v).toDecimalPlaces(dp, Decimal.ROUND_HALF_EVEN).toFixed(dp));
const cash = (v: MoneyValue | null): XlsxCell => (v ? { num: v.amount } : null);

function Preview() {
  return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory." /></section>;
}

function useWriter(onSessionExpired: () => void, refresh: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); refresh(); return true; }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) refresh();
      return false;
    } finally { setBusy(false); }
  }
  return { busy, error, run };
}

function ReadOnlyNote({ readOnly }: { readOnly: boolean }) {
  return readOnly ? <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
    Read only: this workspace is a demo or your role cannot change inventory.</div> : null;
}

function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return <label className={wide ? 'topbar-field wide-field' : 'topbar-field'}><span>{label}</span>{children}</label>;
}

export function InventoryPlanner({ workspace, preview, onSessionExpired, onOpenSettings }:
  Props & { onOpenSettings: (variantId: string) => void }) {
  const { filter } = useReportFilter();
  const [warehouse, setWarehouse] = useState('');
  const body = useApiGet<Planner>(preview || !workspace ? null : profitPath('planner', filter, { warehouse })
    .replace('/profit/', '/inventory/'), workspace, onSessionExpired);
  if (preview) return <Preview />;
  const data = body.data;
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `inventory-planner-${data.as_of}`, 'Planner', [
      ['Warehouse', 'SKU', 'Product', 'Available', 'Reserved', 'Incoming', 'Ordered', 'Velocity / day', 'Days of cover',
        'Days until next order', 'Reorder qty', 'Status', 'Stock value', 'Funds needed', 'Profit at risk',
        'Stock-out days (90)', 'Missed profit', 'Profit forecast 30 days', 'Currency'],
      ...data.items.map(r => [r.warehouse, r.sku, r.title, r.available, r.reserved, r.incoming, r.ordered,
        r.velocity ? { num: r.velocity } : null, r.days_of_cover ? { num: r.days_of_cover } : null,
        r.days_until_next_order ? { num: r.days_until_next_order } : null, r.reorder_qty, STATUS[r.status][0],
        cash(r.stock_value), cash(r.funds_needed), cash(r.profit_at_risk), r.oos_days_90, cash(r.missed_profit),
        cash(r.profit_forecast_30), data.currency])]);
  }
  const stale = data?.items.some(r => r.flags.includes('STALE'));
  return <>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {data && <section className="kpi-grid" aria-label="Inventory totals">
      {([['Stock value at cost', <MoneyText value={data.totals.stock_value} />],
        ['Funds needed to reorder', <MoneyText value={data.totals.funds_needed} />],
        ['Missed profit · 90 days', <MoneyText value={data.totals.missed_profit} />],
        ['Reorder now', data.totals.reorder_now]] as [string, ReactNode][]).map(([label, value]) =>
        <div className="kpi-card" key={label}><span className="kpi-label">{label}</span><strong>{value}</strong></div>)}
    </section>}
    <section className="panel data-table" aria-label="Inventory planner">
      <div className="table-toolbar">
        <Field label="Warehouse"><select value={warehouse} onChange={e => setWarehouse(e.target.value)}>
          <option value="">All warehouses</option>
          {(data?.warehouses ?? []).map(w => <option key={w.id} value={w.id}>{w.code} · {w.name}</option>)}</select></Field>
        {(['csv', 'xlsx'] as const).map(k => <button key={k} type="button" className="secondary-button" disabled={!data?.items.length}
          onClick={() => exportAs(k)}><Download size={15} aria-hidden="true" />{k.toUpperCase()}</button>)}
      </div>
      {stale && <p className="tiny muted" role="status">Some stock counts are older than two days (STALE): planning uses the latest count.</p>}
      {body.loading && !data && <p role="status" className="loading-panel">Loading planner…</p>}
      {data && !data.items.length && <EmptyState title="No stock records" detail="Connect a stock source or add warehouses." />}
      {data && data.items.length > 0 && <div className="table-scroll"><table>
        <caption className="sr-only">Inventory planner as of {data.as_of}, {data.currency}</caption>
        <thead><tr><th scope="col">Product</th><th scope="col">Warehouse</th><th scope="col" className="numeric">Available</th>
          <th scope="col" className="numeric">Incoming · ordered</th><th scope="col" className="numeric">Velocity / day</th>
          <th scope="col" className="numeric">Days of cover</th><th scope="col" className="numeric">Next order in</th>
          <th scope="col" className="numeric">Reorder</th><th scope="col" className="numeric">Stock value</th>
          <th scope="col" className="numeric">Missed profit</th><th scope="col">Status</th>
          <th scope="col"><span className="sr-only">Settings</span></th></tr></thead>
        <tbody>{data.items.map(r => <tr key={`${r.warehouse_id}-${r.variant_id}`}>
          <th scope="row">{r.title}<span className="tiny muted block">{r.sku}</span></th>
          <td className="tiny">{r.warehouse}</td>
          <td className="numeric">{r.available}<span className="tiny muted block">+{r.reserved} reserved</span></td>
          <td className="numeric">{r.incoming} · {r.ordered}</td>
          <td className="numeric">{fixed(r.velocity, 2)}</td><td className="numeric">{fixed(r.days_of_cover)}</td>
          <td className="numeric">{r.days_until_next_order === null ? '—' : `${fixed(r.days_until_next_order, 0)} days`}</td>
          <td className="numeric">{r.reorder_qty || '—'}<span className="tiny muted block">lead {r.lead_days} d</span></td>
          <td className="numeric"><MoneyText value={r.stock_value} /></td>
          <td className="numeric"><MoneyText value={r.missed_profit} />{r.oos_days_90 > 0 &&
            <span className="tiny muted block">{r.oos_days_90} days out</span>}</td>
          <td><StatusBadge tone={STATUS[r.status][1]} label={STATUS[r.status][0]} /></td>
          <td><button type="button" className="secondary-button" aria-label={`Planning settings for ${r.sku}`}
            onClick={() => onOpenSettings(r.variant_id)}><Settings2 size={15} aria-hidden="true" /></button></td>
        </tr>)}</tbody></table></div>}
      <div className="table-footer"><span>Velocity weights 3/7/30/60/180-day windows, stock-out days excluded. Next order in = days
        of cover − (manufacturing + shipping + buffer). Reorder rounds up to carton and MOQ.</span></div>
    </section>
  </>;
}

export function PurchaseOrders({ workspace, csrf, preview, readOnly, onSessionExpired }: WriteProps) {
  const list = useApiGet<{ items: Po[] }>(preview || !workspace ? null : '/inventory/purchase-orders', workspace, onSessionExpired);
  const suppliers = useApiGet<{ items: Supplier[] }>(preview || !workspace || readOnly ? null : '/inventory/suppliers', workspace, onSessionExpired);
  const warehouses = useApiGet<{ items: Warehouse[] }>(preview || !workspace || readOnly ? null : '/inventory/warehouses', workspace, onSessionExpired);
  const products = useApiGet<{ items: { variant_id: string; sku: string }[] }>(preview || !workspace || readOnly ? null : '/products', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(onSessionExpired, list.retry);
  const [draft, setDraft] = useState({ supplier_id: '', warehouse_id: '', currency: 'INR', freight: '', expected_on: '',
    variant_id: '', qty: '', unit_price: '' });
  const [receipts, setReceipts] = useState<Record<string, string>>({});
  if (preview) return <Preview />;
  const set = (p: Partial<typeof draft>) => setDraft({ ...draft, ...p });
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/inventory/purchase-orders', workspace, csrf, {
      supplier_id: draft.supplier_id, warehouse_id: draft.warehouse_id, currency: draft.currency,
      freight: draft.freight || '0', expected_on: draft.expected_on || null,
      lines: [{ variant_id: draft.variant_id, qty: Number(draft.qty), unit_price: draft.unit_price }] }));
  }
  const patch = (po: Po, status: string) => void run(() =>
    send('PATCH', `/inventory/purchase-orders/${po.id}`, workspace, csrf, { revision: po.revision, status }));
  const receive = (po: Po) => void run(() => send('POST', `/inventory/purchase-orders/${po.id}/receive`, workspace, csrf, {
    revision: po.revision, lines: po.lines.filter(l => Number(receipts[l.id]) > 0).map(l => ({ line_id: l.id, qty: Number(receipts[l.id]) })) }))
    .then(ok => { if (ok) setReceipts({}); });
  const closeOrder = (po: Po) => void run(() => send('POST', `/inventory/purchase-orders/${po.id}/close`, workspace, csrf, { revision: po.revision }));
  return <>
    <ReadOnlyNote readOnly={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="New purchase order">
      <h2 className="panel-title">New purchase order</h2>
      <Field label="Supplier"><select required value={draft.supplier_id} onChange={e => {
        const s = suppliers.data?.items.find(x => x.id === e.target.value); set({ supplier_id: e.target.value, currency: s?.currency ?? draft.currency });
      }}><option value="">Choose…</option>{(suppliers.data?.items ?? []).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
      <Field label="Deliver to"><select required value={draft.warehouse_id} onChange={e => set({ warehouse_id: e.target.value })}>
        <option value="">Choose…</option>{(warehouses.data?.items ?? []).map(w => <option key={w.id} value={w.id}>{w.code}</option>)}</select></Field>
      <Field label="Product"><select required value={draft.variant_id} onChange={e => set({ variant_id: e.target.value })}>
        <option value="">Choose…</option>{(products.data?.items ?? []).map(p => <option key={p.variant_id} value={p.variant_id}>{p.sku}</option>)}</select></Field>
      <Field label="Quantity"><input required inputMode="numeric" pattern="^\d{1,7}$" value={draft.qty} onChange={e => set({ qty: e.target.value.trim() })} /></Field>
      <Field label={`Unit price (${draft.currency})`}><input required inputMode="decimal" pattern={AMOUNT_PATTERN} value={draft.unit_price}
        onChange={e => set({ unit_price: e.target.value.trim() })} /></Field>
      <Field label="Freight"><input inputMode="decimal" pattern={AMOUNT_PATTERN} value={draft.freight} onChange={e => set({ freight: e.target.value.trim() })} /></Field>
      <Field label="Expected on"><input type="date" value={draft.expected_on} onChange={e => set({ expected_on: e.target.value })} /></Field>
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Create draft</button>
      <p className="tiny muted">Draft → ordered → shipped → received → closed. Closing turns received units into COGS batches at
        landed cost (unit price + freight per unit).</p>
    </form>}
    <section className="panel data-table" aria-label="Purchase orders">
      <div className="table-scroll"><table><caption className="sr-only">Purchase orders</caption>
        <thead><tr><th scope="col">Order</th><th scope="col">Supplier · warehouse</th><th scope="col">Lines</th>
          <th scope="col" className="numeric">Value</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(po => <tr key={po.id}>
          <th scope="row">{po.number}<span className="tiny muted block">{po.expected_on ? `expected ${po.expected_on}` : ''}</span></th>
          <td className="tiny">{po.supplier}<span className="block">{po.warehouse}</span></td>
          <td className="tiny">{po.lines.map(l => <span key={l.id} className="block">{l.sku} × {l.qty}
            {po.status !== 'draft' && po.status !== 'ordered' && ` · received ${l.received_qty}/${l.shipped_qty}`}
            {!readOnly && ['shipped', 'received'].includes(po.status) && <input aria-label={`Receive ${l.sku} on ${po.number}`}
              className="inline-qty" inputMode="numeric" pattern="^\d{1,7}$" value={receipts[l.id] ?? ''}
              onChange={e => setReceipts({ ...receipts, [l.id]: e.target.value.trim() })} />}</span>)}</td>
          <td className="numeric"><MoneyText value={po.value} /><span className="tiny muted block">+ freight <MoneyText value={po.freight} /></span></td>
          <td>{po.status}{po.pct_received && <span className="tiny muted block">{percent(po.pct_received, 0)} received</span>}</td>
          <td>{!readOnly && <span className="inline-actions">
            {po.status === 'draft' && <button type="button" className="secondary-button" disabled={busy} onClick={() => patch(po, 'ordered')}>Mark ordered</button>}
            {po.status === 'ordered' && <button type="button" className="secondary-button" disabled={busy} onClick={() => patch(po, 'shipped')}>Mark shipped</button>}
            {['shipped', 'received'].includes(po.status) && <>
              <button type="button" className="secondary-button" disabled={busy || !po.lines.some(l => Number(receipts[l.id]) > 0)}
                onClick={() => receive(po)} aria-label={`Receive ${po.number}`}>Receive</button>
              <button type="button" className="secondary-button" disabled={busy || po.received_units === 0}
                onClick={() => closeOrder(po)} aria-label={`Close ${po.number}`}>Close</button></>}
            {['draft', 'ordered'].includes(po.status) && <button type="button" className="secondary-button" disabled={busy}
              onClick={() => patch(po, 'cancelled')} aria-label={`Cancel ${po.number}`}>Cancel</button>}
          </span>}</td></tr>)}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={6}><EmptyState title="No purchase orders"
            detail="Create a draft from the planner's reorder quantities." /></td></tr>}</tbody></table></div>
    </section>
  </>;
}

export function Suppliers({ workspace, csrf, preview, readOnly, onSessionExpired }: WriteProps) {
  const list = useApiGet<{ items: Supplier[] }>(preview || !workspace ? null : '/inventory/suppliers', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(onSessionExpired, list.retry);
  const empty = { name: '', currency: 'INR', mfg_days: '', ship_days: '', payment_terms: '' };
  const [draft, setDraft] = useState(empty);
  if (preview) return <Preview />;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/inventory/suppliers', workspace, csrf, { name: draft.name, currency: draft.currency,
      mfg_days: Number(draft.mfg_days || 0), ship_days: Number(draft.ship_days || 0), payment_terms: draft.payment_terms || null }))
      .then(ok => { if (ok) setDraft(empty); });
  }
  return <>
    <ReadOnlyNote readOnly={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add supplier">
      <h2 className="panel-title">Add supplier</h2>
      <Field label="Name" wide><input required maxLength={120} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></Field>
      <Field label="Currency"><select value={draft.currency} onChange={e => setDraft({ ...draft, currency: e.target.value })}>
        {['INR', 'GBP', 'USD', 'EUR', 'CNY'].map(c => <option key={c}>{c}</option>)}</select></Field>
      <Field label="Manufacturing days"><input inputMode="numeric" pattern="^\d{1,3}$" value={draft.mfg_days}
        onChange={e => setDraft({ ...draft, mfg_days: e.target.value.trim() })} /></Field>
      <Field label="Shipping days"><input inputMode="numeric" pattern="^\d{1,3}$" value={draft.ship_days}
        onChange={e => setDraft({ ...draft, ship_days: e.target.value.trim() })} /></Field>
      <Field label="Payment terms"><input maxLength={120} value={draft.payment_terms} onChange={e => setDraft({ ...draft, payment_terms: e.target.value })} /></Field>
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
    </form>}
    <section className="panel data-table" aria-label="Suppliers">
      <div className="table-scroll"><table><caption className="sr-only">Suppliers</caption>
        <thead><tr><th scope="col">Supplier</th><th scope="col">Currency</th><th scope="col" className="numeric">Lead time</th>
          <th scope="col">Payment terms</th><th scope="col" className="numeric">Open orders</th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(s => <tr key={s.id}><th scope="row">{s.name}</th><td>{s.currency}</td>
          <td className="numeric">{s.mfg_days} + {s.ship_days} days</td><td className="tiny">{s.payment_terms ?? '—'}</td>
          <td className="numeric">{s.open_orders}</td></tr>)}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={5}><EmptyState title="No suppliers" detail="Add the factories and vendors you buy from." /></td></tr>}
        </tbody></table></div></section>
  </>;
}

export function Inbound({ workspace, preview, onSessionExpired }: Props) {
  const list = useApiGet<{ items: Po[] }>(preview || !workspace ? null : '/inventory/shipments', workspace, onSessionExpired);
  if (preview) return <Preview />;
  return <section className="panel data-table" aria-label="Inbound shipments">
    {list.error && <ErrorState message={list.error} retry={list.retry} />}
    <div className="table-scroll"><table><caption className="sr-only">Inbound shipments</caption>
      <thead><tr><th scope="col">Order</th><th scope="col">Warehouse</th><th scope="col">Expected</th>
        <th scope="col" className="numeric">Shipped</th><th scope="col" className="numeric">Received</th>
        <th scope="col" className="numeric">% received</th><th scope="col">Discrepancies</th></tr></thead>
      <tbody>{(list.data?.items ?? []).map(po => <tr key={po.id}><th scope="row">{po.number}<span className="tiny muted block">{po.supplier}</span></th>
        <td>{po.warehouse}</td><td>{po.expected_on ?? '—'}</td><td className="numeric">{po.shipped_units}</td>
        <td className="numeric">{po.received_units}</td><td className="numeric">{percent(po.pct_received, 1)}</td>
        <td className="tiny">{po.lines.some(l => l.discrepancy) ? po.lines.filter(l => l.discrepancy).map(l =>
          <span key={l.id} className="block">{l.sku}: {l.discrepancy! > 0 ? '+' : ''}{l.discrepancy}</span>) : po.status === 'received' ? 'None' : 'Receiving'}</td></tr>)}
        {!list.loading && !list.data?.items.length && <tr><td colSpan={7}><EmptyState title="Nothing inbound" detail="Shipped purchase orders appear here until closed." /></td></tr>}
      </tbody></table></div>
  </section>;
}

interface Recon { warehouse: string; warehouse_id: string; variant_id: string; sku: string; title: string; open: number;
  received: number; shipped: number; removed: number; adjust: number; close_reported: number | null; close_calc: number;
  variance: number | null; status: string }

export function StockHistory({ workspace, preview, onSessionExpired }: Props) {
  const { filter } = useReportFilter();
  const [pick, setPick] = useState<Recon | null>(null);
  const extra: Record<string, string> = pick ? { warehouse: pick.warehouse_id, variant: pick.variant_id } : {};
  const body = useApiGet<{ from: string; to: string; items: Recon[]; series: { day: string; available: number; reserved: number }[] }>(
    preview || !workspace ? null : profitPath('history', filter, extra).replace('/profit/', '/inventory/'), workspace, onSessionExpired);
  if (preview) return <Preview />;
  const data = body.data;
  const items = data?.items ?? [];
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `stock-reconciliation-${data.from}-${data.to}`, 'Reconciliation', [
      ['Warehouse', 'SKU', 'Open', 'Received', 'Shipped', 'Removed', 'Adjustments', 'Close (calculated)', 'Close (reported)', 'Variance', 'Status'],
      ...data.items.map(r => [r.warehouse, r.sku, r.open, r.received, r.shipped, r.removed, r.adjust, r.close_calc,
        r.close_reported, r.variance, r.status])]);
  }
  return <>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    <section className="panel data-table" aria-label="Stock reconciliation">
      <div className="table-toolbar"><h2 className="panel-title">Reconciliation {data && `· ${data.from} to ${data.to}`}</h2>
        {(['csv', 'xlsx'] as const).map(k => <button key={k} type="button" className="secondary-button" disabled={!data?.items.length}
          onClick={() => exportAs(k)}><Download size={15} aria-hidden="true" />{k.toUpperCase()}</button>)}</div>
      {data && <div className="table-scroll"><table><caption className="sr-only">Open + received − shipped − removed ± adjustments vs reported close</caption>
        <thead><tr><th scope="col">Product</th><th scope="col">Warehouse</th><th scope="col" className="numeric">Open</th>
          <th scope="col" className="numeric">Received</th><th scope="col" className="numeric">Shipped</th>
          <th scope="col" className="numeric">Removed</th><th scope="col" className="numeric">Adjust</th>
          <th scope="col" className="numeric">Close calc.</th><th scope="col" className="numeric">Close reported</th>
          <th scope="col" className="numeric">Variance</th><th scope="col"><span className="sr-only">Daily stock</span></th></tr></thead>
        <tbody>{items.map(r => <tr key={`${r.warehouse_id}-${r.variant_id}`}>
          <th scope="row">{r.title}<span className="tiny muted block">{r.sku}</span></th><td className="tiny">{r.warehouse}</td>
          <td className="numeric">{r.open}</td><td className="numeric">{r.received}</td><td className="numeric">{r.shipped}</td>
          <td className="numeric">{r.removed}</td><td className="numeric">{r.adjust}</td><td className="numeric">{r.close_calc}</td>
          <td className="numeric">{r.close_reported ?? '—'}</td>
          <td className="numeric">{r.status === 'BALANCED' ? <StatusBadge tone="success" label="Balanced" />
            : r.status === 'UNKNOWN' ? '—' : <StatusBadge tone="warning" label={`${r.variance! > 0 ? '+' : ''}${r.variance} shrinkage or error`} />}</td>
          <td><button type="button" className="secondary-button" aria-pressed={pick?.variant_id === r.variant_id && pick.warehouse_id === r.warehouse_id}
            aria-label={`Daily stock for ${r.sku} in ${r.warehouse}`} onClick={() => setPick(r)}>Daily</button></td></tr>)}</tbody></table></div>}
    </section>
    {pick && data && data.series.length > 0 && <section className="panel data-table" aria-label={`Daily stock ${pick.sku} ${pick.warehouse}`}>
      <h2 className="panel-title">Daily stock · {pick.sku} · {pick.warehouse}</h2>
      <div className="table-scroll"><table><caption className="sr-only">Daily closing stock</caption>
        <thead><tr><th scope="col">Day</th><th scope="col" className="numeric">Available</th><th scope="col" className="numeric">Reserved</th></tr></thead>
        <tbody>{[...data.series].reverse().slice(0, 120).map(s => <tr key={s.day}><th scope="row">{s.day}</th>
          <td className="numeric">{s.available === 0 ? '0 · out of stock' : s.available}</td>
          <td className="numeric">{s.reserved}</td></tr>)}</tbody></table></div></section>}
  </>;
}

interface Settings { variant_id: string; supplier_id: string | null; mfg_days: number; ship_days: number; buffer_days: number;
  target_days: number; safety_stock: number; growth_pct: string; season: string; weights: string[]; moq: number | null;
  carton: number | null; pipeline_basis: boolean; revision: number | null }

export function ProductSettings({ workspace, csrf, preview, readOnly, onSessionExpired, variantId }: WriteProps & { variantId: string }) {
  const current = useApiGet<Settings>(preview || !workspace ? null : `/inventory/products/${variantId}/settings`, workspace, onSessionExpired);
  const suppliers = useApiGet<{ items: Supplier[] }>(preview || !workspace ? null : '/inventory/suppliers', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(onSessionExpired, current.retry);
  const [edit, setEdit] = useState<Partial<Record<keyof Settings, string | boolean>>>({});
  const [saved, setSaved] = useState(false);
  if (preview) return <Preview />;
  const s = current.data;
  if (!s) return current.error ? <ErrorState message={current.error} retry={current.retry} /> : <p role="status">Loading settings…</p>;
  const val = (k: keyof Settings) => (k in edit ? edit[k] : s[k]) as string | number | boolean | null;
  const weights = (edit.weights as string | undefined) ?? s.weights.join(', ');
  const ints = ['mfg_days', 'ship_days', 'buffer_days', 'target_days', 'safety_stock', 'moq', 'carton'] as const;
  function submit(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { revision: s!.revision, supplier_id: val('supplier_id') || null,
      growth_pct: String(val('growth_pct')), season: String(val('season')), pipeline_basis: !!val('pipeline_basis'),
      weights: weights.split(',').map(w => w.trim()) };
    for (const k of ints) { const v = val(k); body[k] = v === '' || v === null ? null : Number(v); }
    void run(() => send('PUT', `/inventory/products/${variantId}/settings`, workspace, csrf, body))
      .then(ok => { if (ok) { setEdit({}); setSaved(true); } });
  }
  const num = (k: typeof ints[number], label: string) => <Field label={label}><input inputMode="numeric" pattern="^\d{0,7}$"
    disabled={readOnly} value={String(val(k) ?? '')} onChange={e => setEdit({ ...edit, [k]: e.target.value.trim() })} /></Field>;
  return <>
    <ReadOnlyNote readOnly={readOnly} />
    {error && <ErrorState message={error} />}
    {saved && <p role="status" className="tiny">Saved. The planner uses the new settings on its next load.</p>}
    <form className="panel batch-form" onSubmit={submit} aria-label="Planning settings">
      <h2 className="panel-title">Planning settings</h2>
      <Field label="Supplier"><select disabled={readOnly} value={String(val('supplier_id') ?? '')}
        onChange={e => setEdit({ ...edit, supplier_id: e.target.value })}><option value="">None</option>
        {(suppliers.data?.items ?? []).map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
      {num('mfg_days', 'Manufacturing days')}{num('ship_days', 'Shipping days')}{num('buffer_days', 'Buffer days')}
      {num('target_days', 'Target stock days')}{num('safety_stock', 'Safety stock (units)')}{num('moq', 'MOQ (units)')}{num('carton', 'Carton size')}
      <Field label="Growth (fraction)"><input disabled={readOnly} pattern="^-?\d{1,2}(\.\d{1,6})?$" value={String(val('growth_pct'))}
        onChange={e => setEdit({ ...edit, growth_pct: e.target.value.trim() })} /></Field>
      <Field label="Seasonality coefficient"><input disabled={readOnly} pattern="^\d{1,2}(\.\d{1,6})?$" value={String(val('season'))}
        onChange={e => setEdit({ ...edit, season: e.target.value.trim() })} /></Field>
      <Field label="Velocity weights 3/7/30/60/180 days" wide><input disabled={readOnly} value={weights}
        onChange={e => setEdit({ ...edit, weights: e.target.value })} /></Field>
      <label className="tiny inline-check"><input type="checkbox" disabled={readOnly} checked={!!val('pipeline_basis')}
        onChange={e => setEdit({ ...edit, pipeline_basis: e.target.checked })} /> Count incoming and ordered stock in “next order in”</label>
      {!readOnly && <button type="submit" className="primary-button" disabled={busy}>Save</button>}
      <p className="tiny muted">Weights must add up to 1. The default “next order in” counts available + reserved stock only.</p>
    </form>
  </>;
}
