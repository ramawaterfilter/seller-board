/* Layer: organisms > MissingData. Purpose: the products and orders behind the data-quality flags
   (SCR-130, REQ-081), one tab per gap, with the existing cost / courier uploads in place. Lists
   come from /data-quality/items for the bar's own scope and period, so they match the flags. */
import { Suspense, useState } from 'react';
import { Download } from 'lucide-react';
import { Badge, Button, MoneyText, Select, Text } from '../../atoms';
import { Notice, Tabs } from '../../molecules';
import { useApiGet } from '../../../hooks/useApiGet';
import { ROUTES, type ScreenId } from '../../../routes';
import { download } from '../../../utils/xlsx';
import { DataTable, type DataColumn } from '../DataTable';
import { Dialog } from '../Dialog';
import type { CogsItem, MissingDataProps, MissingItems, MissingTab, OrderItem, ProductChoice, UnmappedSku } from './MissingData.Types';

/** Checks each tab lists; everything else goes to "Other". */
const LISTED = new Set(['COGS_MISSING', 'SHIPPING_ESTIMATED', 'COURIER_PARTIAL', 'PAYMENT_FEE_ESTIMATED']);
const COST_COLUMNS = ['sku', 'receipt_date', 'unit_cost', 'currency', 'comment'];

const COGS: DataColumn<CogsItem>[] = [
  { key: 'sku', header: 'SKU', rowHeader: true, cell: r => r.sku ?? '—' },
  { key: 'title', header: 'Product', cell: r => r.title ?? '—' },
  { key: 'store', header: 'Store', cell: r => r.store },
  { key: 'units', header: 'Units', align: 'right', cell: r => r.units },
  { key: 'first', header: 'First sale', cell: r => r.first_day },
];
const NOTES = { hidden: 'Hidden product', merged: 'Merged duplicate (closed months)', unmapped: 'No product match' } as const;
const OTHERS: DataColumn<CogsItem>[] = [
  { key: 'title', header: 'Product', rowHeader: true, cell: r => <>{r.title ?? 'Order lines without a product'}<Text block tone="muted" size="xs" breakAll>{r.sku ?? ''}</Text></> },
  { key: 'note', header: 'Why it is not counted', cell: r => (r.note ? NOTES[r.note] : '—') },
  { key: 'units', header: 'Units', align: 'right', cell: r => r.units },
  { key: 'first', header: 'First sale', cell: r => r.first_day },
];
const order = (r: OrderItem) => r.order_ref ?? '—';
const COURIER: DataColumn<OrderItem>[] = [
  { key: 'order', header: 'Order', rowHeader: true, cell: order },
  { key: 'store', header: 'Store', cell: r => r.store },
  { key: 'day', header: 'Day', cell: r => r.day },
  { key: 'issue', header: 'Shipping / return cost', cell: r => r.issue === 'missing'
    ? <Badge tone="warning" label="Not counted" /> : <Badge tone="info" label="Estimated" /> },
];
const FEES: DataColumn<OrderItem>[] = [
  { key: 'order', header: 'Order', rowHeader: true, cell: order },
  { key: 'store', header: 'Store', cell: r => r.store },
  { key: 'day', header: 'Day', cell: r => r.day },
  { key: 'fee', header: 'Estimated fee', align: 'right', cell: r => <MoneyText value={r.fee ?? null} /> },
];

function shown<T>(data: MissingItems<T> | undefined) {
  return data && data.total > data.items.length
    ? <Text tone="muted" size="xs">Showing the first {data.items.length} of {data.total}.</Text> : null;
}

export function MissingData(p: MissingDataProps) {
  const [tab, setTab] = useState<MissingTab>('cogs');
  const [mapped, setMapped] = useState<Set<string>>(new Set());
  const count = (...codes: string[]) => p.checks.filter(c => codes.includes(c.code)).reduce((n, c) => n + (c.count ?? 0), 0);
  const other = p.checks.filter(c => !LISTED.has(c.code));
  const tabs: { id: MissingTab; label: string }[] = [
    { id: 'cogs', label: `COGS (${count('COGS_MISSING')})` },
    { id: 'courier', label: `Courier (${count('SHIPPING_ESTIMATED', 'COURIER_PARTIAL')})` },
    { id: 'payment_fees', label: `Payment fees (${count('PAYMENT_FEE_ESTIMATED')})` },
    { id: 'other', label: `Other (${other.length})` },
  ];
  const path = p.open && tab !== 'other' ? `/data-quality/items?kind=${tab}&${p.query}` : null;
  const list = useApiGet<MissingItems<CogsItem & OrderItem>>(path, p.workspace, p.onSessionExpired);
  const done = () => { list.retry(); p.onChanged(); };
  // a reload (filter change, after an upload) shows loading, never the previous period's rows
  const data = !list.loading && list.data?.kind === tab ? list.data : undefined;
  const loading = list.loading;

  const unmapped = (data?.unmapped ?? []).filter(u => !mapped.has(`${u.store_id}|${u.channel_sku}`));
  const products = useApiGet<{ items: ProductChoice[] }>(p.mapSku && tab === 'cogs' && unmapped.length ? '/products' : null,
    p.workspace, p.onSessionExpired);
  const choices = (products.data?.items ?? []).filter(c => !c.hidden);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [mapping, setMapping] = useState('');
  const [mapError, setMapError] = useState('');
  const rowKey = (u: UnmappedSku) => `${u.store_id}|${u.channel_sku}`;
  async function map(u: UnmappedSku) {
    if (!p.mapSku || !picked[rowKey(u)]) return;
    setMapping(rowKey(u)); setMapError('');
    try { await p.mapSku(u.store_id, u.channel_sku, picked[rowKey(u)]); setMapped(new Set(mapped).add(rowKey(u))); done(); }
    catch (err) { setMapError(err instanceof Error ? err.message : 'The SKU could not be mapped.'); }
    finally { setMapping(''); }
  }
  const UNMAPPED: DataColumn<UnmappedSku>[] = [
    { key: 'sku', header: 'SKU on the order', rowHeader: true, cell: u => <Text breakAll>{u.channel_sku || '(no SKU)'}</Text> },
    { key: 'store', header: 'Store', cell: u => u.store ?? '—' },
    { key: 'units', header: 'Units', align: 'right', cell: u => u.units },
    { key: 'first', header: 'First sale', cell: u => u.first_day },
    ...(p.mapSku ? [{ key: 'map', header: 'Map to product', cell: (u: UnmappedSku) => <span className="flex flex-wrap items-center gap-2">
      <Select aria-label={`Product for ${u.channel_sku || `(no SKU) ${u.store ?? ''}`}`} value={picked[rowKey(u)] ?? ''} disabled={!u.channel_sku}
        onChange={e => setPicked({ ...picked, [rowKey(u)]: e.target.value })}>
        <option value="">{products.loading ? 'Loading products…' : 'Choose a product'}</option>
        {choices.map(c => <option key={c.variant_id} value={c.variant_id}>{c.title}{c.sku ? ` · ${c.sku}` : ''}</option>)}</Select>
      <Button variant="secondary" disabled={!picked[rowKey(u)] || !!mapping} loading={mapping === rowKey(u)}
        aria-label={`Map ${u.channel_sku || `(no SKU) ${u.store ?? ''}`}`} onClick={() => void map(u)}>Map</Button></span> }] : []),
  ];

  function costCsv() {
    // merged duplicates' rows sit in closed months (the import refuses them); titles are untrusted
    const rows = [...(data?.items ?? []), ...(data?.others ?? []).filter(r => r.note !== 'merged')].filter(r => r.sku);
    download('csv', 'missing-cogs', 'Missing COGS',
      [COST_COLUMNS, ...rows.map(r => [r.sku, r.first_day, '', r.currency, (r.title ?? '').replace(/^[=+\-@\t\r]+/, '')])]);
  }

  return <Dialog open={p.open} title="Missing data" onClose={p.onClose} wide>
    <div className="flex flex-col gap-4 px-5 pb-5 pt-2">
      <Tabs label="Missing data" tabs={tabs} active={tab} onSelect={setTab} idPrefix="missing" />
      <div role="tabpanel" id={`missing-panel-${tab}`} aria-labelledby={`missing-tab-${tab}`} className="flex flex-col gap-4">
        {list.error && tab !== 'other' && <Notice tone="warning">{list.error}</Notice>}
        {tab === 'cogs' && <>
          <Text tone="muted">Products sold in this period without a cost. Download them as a cost CSV, fill in
            unit_cost (receipt_date is the first sale day), then upload it below.</Text>
          <div><Button variant="secondary" disabled={!data?.items.length && !data?.others?.length} onClick={costCsv}
            icon={<Download size={16} aria-hidden="true" />}>Download as cost CSV</Button></div>
          <DataTable caption="Products without COGS" columns={COGS} rows={data?.items ?? []} rowKey={r => r.variant_id}
            loading={loading} empty={{ title: 'Nothing missing', detail: 'Every product sold in this period has a cost.' }} />
          {shown(data)}
          {!!data?.others?.length && <>
            <Text tone="muted">Also sold without a cost, but left out of the data-quality count. Their sales still count in
              totals with COGS missing: add a cost, or merge a duplicate into the real product on Products &amp; COGS.</Text>
            <DataTable caption="Other products without COGS" columns={OTHERS} rows={data.others} rowKey={r => r.variant_id} />
          </>}
          {unmapped.length > 0 && <>
            <Text tone="muted">Order lines whose SKU matches no product (for example a subscription app's renewal lines).
              {p.mapSku ? ' Map each SKU to the product it ships; past orders are re-matched and get that product\'s cost.' : ''}</Text>
            {mapError && <Notice tone="warning">{mapError}</Notice>}
            <DataTable caption="SKUs without a product" columns={UNMAPPED} rows={unmapped} rowKey={rowKey} />
          </>}
          {p.renderCogsUpload && <Suspense fallback={null}>{p.renderCogsUpload(done)}</Suspense>}
        </>}
        {tab === 'courier' && <>
          <Text tone="muted">Orders without a matched courier charge. "Estimated" uses your shipping profile; "Not
            counted" has no profile, so its cost is missing from profit. Upload the courier invoice to replace both.</Text>
          <DataTable caption="Orders without courier charges" columns={COURIER} rows={data?.items ?? []} rowKey={r => r.order_id}
            loading={loading} empty={{ title: 'Nothing missing', detail: 'Every order has a courier charge.' }} />
          {shown(data)}
          {p.renderCourierUpload && data && <Suspense fallback={null}>{p.renderCourierUpload(data.stores, done)}</Suspense>}
        </>}
        {tab === 'payment_fees' && <>
          <Notice tone="info">These fees are estimated from your payment-fee rules. The actual fees arrive with the
            Shopify Payments payout sync and replace each estimate; there is nothing to upload.</Notice>
          <DataTable caption="Orders with estimated payment fees" columns={FEES} rows={data?.items ?? []} rowKey={r => r.order_id}
            loading={loading} empty={{ title: 'Nothing estimated', detail: 'Every order has its actual payment fee.' }} />
          {shown(data)}
        </>}
        {tab === 'other' && (other.length ? <ul className="m-0 flex list-none flex-col gap-2 p-0">{other.map(c => {
          const target = c.screen && c.screen in ROUTES ? c.screen as ScreenId : null;
          return <li key={`${c.code}-${c.source ?? ''}`} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line px-3 py-2">
            <span><Text>{c.label}{c.source ? ` · ${c.source}` : ''}</Text><Text block tone="muted" size="xs">{c.detail}</Text></span>
            {target && <Button variant="secondary" onClick={() => { p.onClose(); p.go(target); }}>Fix<span className="sr-only"> {c.label}</span></Button>}
          </li>;
        })}</ul> : <Text tone="muted">No other issues.</Text>)}
      </div>
    </div>
  </Dialog>;
}
