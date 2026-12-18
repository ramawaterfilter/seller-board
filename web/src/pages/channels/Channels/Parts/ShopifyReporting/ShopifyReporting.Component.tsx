import { useState } from 'react';
import { Database, Link2, ShieldCheck } from 'lucide-react';
import { api, ApiError } from '../../../../../services/http';
import { Badge, Button, MoneyText, Select, Text, Textarea, When } from '../../../../../components/atoms';
import { Field, Notice } from '../../../../../components/molecules';
import { DataTable, Dialog, type DataColumn } from '../../../../../components/organisms';
import type { Day, Gdpr, ShopifyReportingProps, Summary } from './ShopifyReporting.Types';

/* Raw Shopify data into the reports (WP-12, M9): link the connection to a store (its legal entity,
   currency and timezone), bring the latest raw records into the ledger (idempotent: a replay
   changes nothing), check raw against the ledger per day, and answer GDPR requests. Totals come
   from the API as 4-dp strings; this panel never does money arithmetic. */
const DAYS: DataColumn<Day>[] = [
  { key: 'day', header: 'Day', rowHeader: true, cell: d => d.day },
  { key: 'raw', header: 'Raw orders', align: 'right', cell: d => d.raw_orders },
  { key: 'ledger', header: 'In reports', align: 'right', cell: d => d.ledger_orders },
  { key: 'raw-total', header: 'Raw total', align: 'right', cell: d => <MoneyText value={d.raw_total} /> },
  { key: 'ledger-total', header: 'Reports total', align: 'right', cell: d => <MoneyText value={d.ledger_total} /> },
  { key: 'check', header: 'Check', cell: d => (d.matched ? <Badge tone="success" label="Matches" /> : <Badge tone="warning" label="Differs" />) },
];

export function ShopifyReporting({ c, workspace, csrf, stores, disabled, onChanged, onSessionExpired }: ShopifyReportingProps) {
  const [storeId, setStoreId] = useState(c.store_id ?? '');
  const [summary, setSummary] = useState<Summary | null>(null);
  const [days, setDays] = useState<Day[] | null>(null);
  const [gdpr, setGdpr] = useState<Gdpr[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [handling, setHandling] = useState<Gdpr | null>(null);
  const [notes, setNotes] = useState('');
  const headers = { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf };
  const candidates = stores.filter(s => s.channel === 'shopify' && s.active && s.market === c.country);
  const linked = stores.find(s => s.id === c.store_id);
  const tz = c.timezone ?? 'UTC';
  async function run<T>(fn: () => Promise<T>) {
    setBusy(true); setError('');
    try { return await fn(); } catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The action failed.');
    } finally { setBusy(false); }
    return undefined;
  }
  const loadGdpr = async () => setGdpr((await api<{ items: Gdpr[] }>(`/connectors/shopify/${c.id}/gdpr`, { headers: { 'X-Workspace-Id': workspace } })).items);
  const off = disabled || busy;
  const privacy: DataColumn<Gdpr>[] = [
    { key: 'topic', header: 'Request', rowHeader: true, cell: g => g.topic },
    { key: 'received', header: 'Received', cell: g => <When value={g.received_at} tz={tz} /> },
    { key: 'due', header: 'Answer by', cell: g => <When value={g.due_by} tz={tz} /> },
    { key: 'status', header: <span className="sr-only">Status</span>, cell: g => (g.handled_at ? <Badge tone="success" label="Handled" />
      : <Button variant="secondary" disabled={off} aria-label={`Mark ${g.topic} handled`}
        onClick={() => { setNotes(''); setError(''); setHandling(g); }}>Mark handled</Button>) },
  ];

  return <div role="group" className="flex flex-col gap-3" aria-label={`Reporting for ${linked?.name ?? 'this store'}`}>
    <h3 className="m-0 flex items-center gap-2"><Database size={16} aria-hidden="true" /><Text weight="medium">Reporting</Text></h3>
    {error && <Notice tone="danger">{error}</Notice>}
    <div className="flex flex-wrap items-end gap-2">
      <Field label="Reports into store">{f => <Select {...f} value={storeId} disabled={off} onChange={e => setStoreId(e.target.value)}>
        <option value="">Choose a {c.country} Shopify store…</option>
        {candidates.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
      {storeId !== (c.store_id ?? '') && <Button variant="secondary" disabled={off || !storeId} icon={<Link2 size={16} aria-hidden="true" />}
        onClick={() => void run(async () => { await api(`/connectors/shopify/${c.id}/store`, { method: 'POST', headers,
          body: JSON.stringify({ store_id: storeId, revision: c.revision }) }); onChanged(); })}>Link</Button>}
      <Button variant="secondary" disabled={off || !c.store_id}
        onClick={() => void run(async () => { setSummary(await api<Summary>(`/connectors/shopify/${c.id}/normalize`, { method: 'POST', headers, timeoutMs: 120000 })); onChanged(); })}>
        Bring into reports</Button>
      {c.sync_due && <Badge tone="info" label="Shopify sent changes · sync due" />}
    </div>
    <Text as="p" size="xs" tone="muted">Last brought in: <When value={c.normalized_at} tz={tz} />. Each sync does this automatically once the store is linked.
      Sales channel and ship-to region are not read yet (no customer addresses are requested), so draft orders and regions show as unknown.</Text>
    {summary && <Notice tone="success">
      <Text block weight="medium">{summary.orders.orders_written} orders updated · {summary.orders.orders_unchanged} unchanged · {summary.orders.refund_rows} refund rows</Text>
      <Text block size="xs" tone="muted">{summary.catalogue.sku_maps_added} new SKU links · {summary.inventory.snapshots} stock counts{summary.orders.orders_invalid ? ` · ${summary.orders.orders_invalid} orders could not be read` : ''}</Text>
      {summary.orders.unmapped_skus.length > 0 && <Text block size="xs" tone="muted">SKUs without a product: {summary.orders.unmapped_skus.slice(0, 5).join(', ')}{summary.orders.unmapped_skus.length > 5 ? '…' : ''} (COGS stays missing until mapped)</Text>}
      {summary.inventory.unmapped_locations.length > 0 && <Text block size="xs" tone="muted">Locations without a warehouse: {summary.inventory.unmapped_locations.join(', ')} </Text>}
      {summary.inventory.unmapped_locations.length > 0 && <div><Button variant="ghost" onClick={() => {
        window.history.pushState(null, '', '/inventory/history?tab=locations'); window.dispatchEvent(new PopStateEvent('popstate')); }}>
        Map locations to warehouses</Button></div>}
      {Object.keys(summary.orders.flags).length > 0 && <Text block size="xs" tone="muted">Checks: {Object.entries(summary.orders.flags).map(([k, v]) => `${k.replaceAll('_', ' ').toLowerCase()} × ${v}`).join(', ')}</Text>}
    </Notice>}
    <div className="flex flex-wrap gap-2">
      <Button variant="ghost" disabled={off || !c.store_id} onClick={() => void run(async () =>
        setDays((await api<{ days: Day[] }>(`/connectors/shopify/${c.id}/reconciliation`, { headers: { 'X-Workspace-Id': workspace } })).days))}>Check raw against reports</Button>
      <Button variant="ghost" disabled={off} icon={<ShieldCheck size={16} aria-hidden="true" />} onClick={() => void run(loadGdpr)}>Privacy requests</Button>
    </div>
    {days && <DataTable caption="Raw orders against the ledger by day" columns={DAYS} rows={days.slice(0, 31)} rowKey={d => d.day}
      empty={{ title: 'No orders yet' }} />}
    {gdpr && <DataTable caption="GDPR requests from Shopify" columns={privacy} rows={gdpr} rowKey={g => g.id}
      empty={{ title: 'No privacy requests received', detail: 'Only hashed customer ids are ever stored.' }} />}
    {handling && <Dialog open title={`Mark ${handling.topic} handled`} onClose={() => setHandling(null)}>
      <form className="flex flex-col gap-4 px-5 pb-5 pt-2" onSubmit={e => {
        e.preventDefault();
        void run(async () => { await api(`/connectors/shopify/${c.id}/gdpr/${handling.id}/handled`, { method: 'POST', headers,
          body: JSON.stringify({ notes }) }); await loadGdpr(); setHandling(null); });
      }}>
        {error && <Notice tone="danger">{error}</Notice>}
        <Field label="How was this request handled?">{f => <Textarea {...f} required value={notes}
          onChange={e => setNotes(e.target.value)} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={busy} disabled={!notes.trim()}>Mark handled</Button>
          <Button variant="ghost" onClick={() => setHandling(null)}>Cancel</Button>
        </div>
      </form>
    </Dialog>}
  </div>;
}
