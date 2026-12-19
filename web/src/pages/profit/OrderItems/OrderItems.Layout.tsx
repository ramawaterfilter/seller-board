import { useEffect, useState } from 'react';
import { Download, Search } from 'lucide-react';
import { Badge, Button, Input, MoneyText, Select, Text, When } from '../../../components/atoms';
import { Field, Flags, Panel } from '../../../components/molecules';
import { DataTable, PAGE_SIZES, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type Metrics, type OrderItem, type OrderItems as OrderItemsBody } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { regionName } from '../../../utils/geo';
import { download, type XlsxCell } from '../../../utils/xlsx';
import type { OrderItemsProps, OrderSort } from './OrderItems.Types';

/* Order items (SCR-017, REQ-016): every order in the period with its own P&L. Order-linked
   amounts (lines, refunds, fees, fulfilment) are exact; store-level fees, advertising and
   expenses are allocated by sales share (CALC-023) so orders add up to the P&L. Orders left
   out by inclusion rules or returned to origin are not listed. */
const REFUND_LABELS = { none: 'Completed', partial: 'Partially refunded', full: 'Fully refunded' };
const COLUMNS: DataColumn<OrderItem>[] = [
  { key: 'order', header: 'Order', rowHeader: true, cell: o => <>{o.order_ref ?? 'Unknown order'}<Text block tone="muted" size="xs">
    {o.placed_at && o.timezone ? <When value={o.placed_at} tz={o.timezone} /> : '—'}</Text></> },
  { key: 'products', header: 'Products', cell: o => <Text size="xs">{o.products.join(', ') || o.skus.join(', ')}</Text> },
  { key: 'store', header: 'Store · destination', cell: o => <Text size="xs">{o.store}
    <Text block size="xs">{o.region ? regionName(o.region) : '—'} · {o.sales_channel ?? o.channel}</Text></Text> },
  { key: 'units', header: 'Net units', align: 'right', cell: o => o.metrics.units },
  { key: 'sales', header: 'Sales incl. tax', align: 'right', cell: o => <MoneyText value={o.metrics.sales} /> },
  { key: 'net', header: 'Net profit', align: 'right', cell: o => <MoneyText value={o.metrics.net_profit} /> },
  { key: 'status', header: 'Status', cell: o => <span className="inline-flex flex-wrap gap-1">
    <Badge tone={o.refund_state === 'none' ? 'success' : 'warning'} label={REFUND_LABELS[o.refund_state]} /><Flags flags={o.metrics.flags} /></span> },
];

export function OrderItems({ workspace, preview, onSessionExpired }: OrderItemsProps) {
  const { filter } = useReportFilter();
  const [text, setText] = useState('');
  const [q, setQ] = useState('');
  const [sort, setSort] = useState<OrderSort>('date');
  const [offset, setOffset] = useState(0);
  const [PAGE, setPage] = useState<number>(PAGE_SIZES[0]);  // server pages: 20 / 50 / 100
  useEffect(() => setOffset(0), [q, sort, filter]);
  const body = useApiGet<OrderItemsBody>(preview || !workspace ? null
    : profitPath('order-items', filter, { q, sort, offset: String(offset), limit: String(PAGE) }), workspace, onSessionExpired);
  if (preview) return <Panel title="Order items"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load orders" /></Panel>;
  const data = body.data;

  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    const money = (v: Metrics['sales']): XlsxCell => (v ? { num: v.amount } : null);
    download(kind, `order-items-${data.from}-${data.to}-p${offset / PAGE + 1}`, 'Order items', [
      ['Order', 'Placed', 'Store', 'Channel', 'Products', 'SKUs', 'Destination', 'Net units', 'Sales incl. tax', 'Cost of goods',
        'Gross profit', 'Net profit', 'Status', 'Currency', 'Flags'],
      ...data.items.map(o => [o.order_ref, o.placed_at, o.store, o.sales_channel ?? o.channel, o.products.join('; '),
        o.skus.join('; '), o.region, o.metrics.units, money(o.metrics.sales), money(o.metrics.cogs), money(o.metrics.gross_profit),
        money(o.metrics.net_profit), REFUND_LABELS[o.refund_state], data.currency, o.metrics.flags.join(' ')])]);
  }
  return <Panel title="Order items" flush
    actions={<>
      <form role="search" className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); setQ(text.trim()); }}>
        <Field label="Order or SKU">{control =>
          <Input {...control} value={text} onChange={e => setText(e.target.value)} placeholder="Order reference or SKU" />}</Field>
        <Button type="submit" variant="secondary" icon={<Search size={16} aria-hidden="true" />}>Search</Button></form>
      <Field label="Sort by">{control => <Select {...control} value={sort} onChange={e => setSort(e.target.value as OrderSort)}>
        <option value="date">Newest first</option><option value="sales">Sales</option><option value="net_profit">Net profit</option></Select>}</Field>
      <div role="group" aria-label="Export" className="flex gap-2">
        <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('csv')} disabled={!data?.items.length}>CSV</Button>
        <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('xlsx')} disabled={!data?.items.length}>XLSX</Button>
      </div>
    </>}
    footer={data && <div className="flex flex-wrap items-center justify-between gap-2">
      <span>{data.total} orders · page {Math.floor(offset / PAGE) + 1} of {Math.max(1, Math.ceil(data.total / PAGE))}
        {' '}· net profit includes allocated fees, advertising and expenses</span>
      <span className="flex flex-wrap items-center gap-2">
        <span className="w-32"><Select aria-label="Orders per page" value={PAGE}
          onChange={e => { setPage(Number(e.target.value)); setOffset(0); }}>
          {PAGE_SIZES.map(n => <option key={n} value={n}>{n} / page</option>)}</Select></span>
        <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>Previous</Button>
        <Button variant="secondary" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</Button>
      </span></div>}>
    {body.error && <div className="px-4 pb-4"><ErrorState message={body.error} retry={body.retry} /></div>}
    {(data || !body.error) && <DataTable columns={COLUMNS} rows={data?.items ?? []} rowKey={o => o.order_id} paginate={false}
      caption={data ? `Orders ${data.from} to ${data.to}, ${data.currency}` : 'Orders'} loading={body.loading && !data}
      empty={q ? { title: 'No order matches', detail: 'Search looks at order references and SKUs' }
        : { title: 'No orders in this period', detail: 'Missing history is not a confirmed zero' }} />}
  </Panel>;
}
