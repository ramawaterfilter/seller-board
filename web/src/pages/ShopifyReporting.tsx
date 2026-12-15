import { useState } from 'react';
import { Database, Link2, ShieldCheck } from 'lucide-react';
import { api, ApiError } from '../api';
import { StatusBadge } from '../components/ui';
import { When } from '../components/When';
import { Money } from '../components/ui/Money';

/* Raw Shopify data into the reports (WP-12, M9): link the connection to a store (its legal entity,
   currency and timezone), bring the latest raw records into the ledger (idempotent: a replay
   changes nothing), check raw against the ledger per day, and answer GDPR requests. Totals come
   from the API as 4-dp strings; this panel never does money arithmetic. */
export interface LinkedConnection {
  id: string; country: string; timezone: string | null; revision: number;
  store_id: string | null; sync_due: boolean; normalized_at: string | null;
}
interface Store { id: string; name: string; channel: string; market: string; active: boolean }
interface Summary {
  catalogue: { variants_created: number; sku_maps_added: number };
  inventory: { snapshots: number; unmapped_locations: string[]; unmapped_items: number };
  orders: { orders_written: number; orders_unchanged: number; orders_invalid: number; refund_rows: number; unmapped_skus: string[]; flags: Record<string, number> };
}
interface Day { day: string; raw_orders: number; ledger_orders: number; matched: boolean;
  raw_total: { amount: string; currency: string } | null; ledger_total: { amount: string; currency: string } | null }
interface Gdpr { id: string; topic: string; received_at: string; due_by: string; handled_at: string | null }

export function ShopifyReporting({ c, workspace, csrf, stores, disabled, onChanged, onSessionExpired }: {
  c: LinkedConnection; workspace: string; csrf: string; stores: Store[]; disabled: boolean;
  onChanged: () => void; onSessionExpired: () => void;
}) {
  const [storeId, setStoreId] = useState(c.store_id ?? '');
  const [summary, setSummary] = useState<Summary | null>(null);
  const [days, setDays] = useState<Day[] | null>(null);
  const [gdpr, setGdpr] = useState<Gdpr[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const headers = { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf };
  const candidates = stores.filter(s => s.channel === 'shopify' && s.active && s.market === c.country);
  const linked = stores.find(s => s.id === c.store_id);
  async function run<T>(fn: () => Promise<T>) {
    setBusy(true); setError('');
    try { return await fn(); } catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The action failed.');
    } finally { setBusy(false); }
    return undefined;
  }
  const off = disabled || busy;
  return <div className="shopify-reporting" aria-label={`Reporting for ${linked?.name ?? 'this store'}`}>
    <h3 className="panel-title"><Database size={16} aria-hidden="true" /> Reporting</h3>
    {error && <p className="connection-error" role="alert">{error}</p>}
    <div className="inline-actions">
      <label className="topbar-field"><span>Reports into store</span>
        <select value={storeId} disabled={off} onChange={e => setStoreId(e.target.value)}>
          <option value="">Choose a {c.country} Shopify store…</option>
          {candidates.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      {storeId !== (c.store_id ?? '') && <button type="button" className="secondary-button" disabled={off || !storeId}
        onClick={() => void run(async () => { await api(`/connectors/shopify/${c.id}/store`, { method: 'POST', headers,
          body: JSON.stringify({ store_id: storeId, revision: c.revision }) }); onChanged(); })}><Link2 size={15} aria-hidden="true" />Link</button>}
      <button type="button" className="primary-button" disabled={off || !c.store_id}
        onClick={() => void run(async () => { setSummary(await api<Summary>(`/connectors/shopify/${c.id}/normalize`, { method: 'POST', headers, timeoutMs: 120000 })); onChanged(); })}>
        Bring into reports</button>
      {c.sync_due && <StatusBadge tone="info" label="Shopify sent changes · sync due" />}
    </div>
    <p className="tiny muted">Last brought in: <When value={c.normalized_at} tz={c.timezone ?? 'UTC'} />. Each sync does this automatically once the store is linked.
      Sales channel and ship-to region are not read yet (no customer addresses are requested), so draft orders and regions show as unknown.</p>
    {summary && <div className="job-status" role="status"><strong>{summary.orders.orders_written} orders updated · {summary.orders.orders_unchanged} unchanged · {summary.orders.refund_rows} refund rows</strong>
      <span>{summary.catalogue.sku_maps_added} new SKU links · {summary.inventory.snapshots} stock counts{summary.orders.orders_invalid ? ` · ${summary.orders.orders_invalid} orders could not be read` : ''}</span>
      {summary.orders.unmapped_skus.length > 0 && <span>SKUs without a product: {summary.orders.unmapped_skus.slice(0, 5).join(', ')}{summary.orders.unmapped_skus.length > 5 ? '…' : ''} (COGS stays missing until mapped)</span>}
      {summary.inventory.unmapped_locations.length > 0 && <span>Locations without a warehouse: {summary.inventory.unmapped_locations.join(', ')} (map them under Inventory)</span>}
      {Object.keys(summary.orders.flags).length > 0 && <span>Checks: {Object.entries(summary.orders.flags).map(([k, v]) => `${k.replaceAll('_', ' ').toLowerCase()} × ${v}`).join(', ')}</span>}
    </div>}
    <div className="inline-actions">
      <button type="button" className="text-button" disabled={off || !c.store_id} onClick={() => void run(async () =>
        setDays((await api<{ days: Day[] }>(`/connectors/shopify/${c.id}/reconciliation`, { headers: { 'X-Workspace-Id': workspace } })).days))}>Check raw against reports</button>
      <button type="button" className="text-button" disabled={off} onClick={() => void run(async () =>
        setGdpr((await api<{ items: Gdpr[] }>(`/connectors/shopify/${c.id}/gdpr`, { headers: { 'X-Workspace-Id': workspace } })).items))}>
        <ShieldCheck size={15} aria-hidden="true" />Privacy requests</button>
    </div>
    {days && <div className="table-scroll"><table><caption className="sr-only">Raw orders against the ledger by day</caption>
      <thead><tr><th scope="col">Day</th><th scope="col" className="numeric">Raw orders</th><th scope="col" className="numeric">In reports</th>
        <th scope="col" className="numeric">Raw total</th><th scope="col" className="numeric">Reports total</th><th scope="col">Check</th></tr></thead>
      <tbody>{days.slice(0, 31).map(d => <tr key={d.day}><th scope="row">{d.day}</th><td className="numeric">{d.raw_orders}</td><td className="numeric">{d.ledger_orders}</td>
        <td className="numeric">{d.raw_total ? <Money value={d.raw_total.amount} currency={d.raw_total.currency} /> : '—'}</td>
        <td className="numeric">{d.ledger_total ? <Money value={d.ledger_total.amount} currency={d.ledger_total.currency} /> : '—'}</td>
        <td>{d.matched ? <StatusBadge tone="success" label="Matches" /> : <StatusBadge tone="warning" label="Differs" />}</td></tr>)}
        {!days.length && <tr><td colSpan={6}>No orders yet.</td></tr>}</tbody></table></div>}
    {gdpr && <div className="table-scroll"><table><caption className="sr-only">GDPR requests from Shopify</caption>
      <thead><tr><th scope="col">Request</th><th scope="col">Received</th><th scope="col">Answer by</th><th scope="col"><span className="sr-only">Status</span></th></tr></thead>
      <tbody>{gdpr.map(g => <tr key={g.id}><th scope="row">{g.topic}</th><td><When value={g.received_at} tz={c.timezone ?? 'UTC'} /></td>
        <td><When value={g.due_by} tz={c.timezone ?? 'UTC'} /></td>
        <td>{g.handled_at ? <StatusBadge tone="success" label="Handled" /> : <button type="button" className="secondary-button" disabled={off}
          aria-label={`Mark ${g.topic} handled`} onClick={() => { const notes = window.prompt('How was this request handled?');
            if (notes) void run(async () => { await api(`/connectors/shopify/${c.id}/gdpr/${g.id}/handled`, { method: 'POST', headers, body: JSON.stringify({ notes }) });
              setGdpr((await api<{ items: Gdpr[] }>(`/connectors/shopify/${c.id}/gdpr`, { headers: { 'X-Workspace-Id': workspace } })).items); }); }}>Mark handled</button>}</td></tr>)}
        {!gdpr.length && <tr><td colSpan={4}>No privacy requests received. Only hashed customer ids are ever stored.</td></tr>}</tbody></table></div>}
  </div>;
}
