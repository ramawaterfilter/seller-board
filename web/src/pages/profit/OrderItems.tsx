import { useEffect, useState } from 'react';
import { Download, Search } from 'lucide-react';
import { EmptyState, ErrorState } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { When } from '../../components/ui/When';
import { profitPath, useApiGet, type Metrics, type OrderItems as OrderItemsBody } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { download, type XlsxCell } from '../../xlsx';
import { Flags } from './format';
import { MoneyText } from '../../components/atoms/Money';
import { regionName } from './geo';

/* Order items (SCR-017, REQ-016): every order in the period with its own P&L. Order-linked
   amounts (lines, refunds, fees, fulfilment) are exact; store-level fees, advertising and
   expenses are allocated by sales share (CALC-023) so orders add up to the P&L. Orders left
   out by inclusion rules or returned to origin are not listed. */
const REFUND_LABELS = { none: 'Completed', partial: 'Partially refunded', full: 'Fully refunded' };
const PAGE = 50;

export function OrderItems({ workspace, preview, onSessionExpired }: { workspace: string; preview: boolean; onSessionExpired: () => void }) {
  const { filter } = useReportFilter();
  const [text, setText] = useState('');
  const [q, setQ] = useState('');
  const [sort, setSort] = useState<'date' | 'sales' | 'net_profit'>('date');
  const [offset, setOffset] = useState(0);
  useEffect(() => setOffset(0), [q, sort, filter]);
  const body = useApiGet<OrderItemsBody>(preview || !workspace ? null
    : profitPath('order-items', filter, { q, sort, offset: String(offset), limit: String(PAGE) }), workspace, onSessionExpired);
  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load orders." /></section>;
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
  return <section className="panel data-table" aria-label="Order items">
    <div className="table-toolbar">
      <form className="inline-actions" role="search" onSubmit={e => { e.preventDefault(); setQ(text.trim()); }}>
        <label className="topbar-field"><span>Order or SKU</span>
          <input value={text} onChange={e => setText(e.target.value)} placeholder="SYNTH-IN-… or SKU" /></label>
        <button type="submit" className="secondary-button"><Search size={15} aria-hidden="true" />Search</button></form>
      <label className="topbar-field"><span>Sort by</span><select value={sort} onChange={e => setSort(e.target.value as typeof sort)}>
        <option value="date">Newest first</option><option value="sales">Sales</option><option value="net_profit">Net profit</option></select></label>
      <button type="button" className="secondary-button" onClick={() => exportAs('csv')} disabled={!data?.items.length}>
        <Download size={15} aria-hidden="true" />CSV</button>
      <button type="button" className="secondary-button" onClick={() => exportAs('xlsx')} disabled={!data?.items.length}>
        <Download size={15} aria-hidden="true" />XLSX</button>
    </div>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {body.loading && !data && <p role="status" className="loading-panel">Loading orders…</p>}
    {data && !data.items.length && <EmptyState title={q ? 'No order matches' : 'No orders in this period'}
      detail={q ? 'Search looks at order references and SKUs.' : 'Missing history is not a confirmed zero.'} />}
    {data && data.items.length > 0 && <div className="table-scroll"><table>
      <caption className="sr-only">Orders {data.from} to {data.to}, {data.currency}</caption>
      <thead><tr><th scope="col">Order</th><th scope="col">Products</th><th scope="col">Store · destination</th>
        <th scope="col" className="numeric">Net units</th><th scope="col" className="numeric">Sales incl. tax</th>
        <th scope="col" className="numeric">Net profit</th><th scope="col">Status</th></tr></thead>
      <tbody>{data.items.map(o => <tr key={o.order_id}>
        <th scope="row">{o.order_ref ?? 'Unknown order'}<span className="tiny muted block">
          {o.placed_at && o.timezone ? <When value={o.placed_at} tz={o.timezone} /> : '—'}</span></th>
        <td className="tiny">{o.products.join(', ') || o.skus.join(', ')}</td>
        <td className="tiny">{o.store}<span className="block">{o.region ? regionName(o.region) : '—'} · {o.sales_channel ?? o.channel}</span></td>
        <td className="numeric">{o.metrics.units}</td>
        <td className="numeric"><MoneyText value={o.metrics.sales} /></td>
        <td className="numeric"><MoneyText value={o.metrics.net_profit} /></td>
        <td><StatusBadge tone={o.refund_state === 'none' ? 'success' : 'warning'} label={REFUND_LABELS[o.refund_state]} />
          <Flags flags={o.metrics.flags} /></td></tr>)}</tbody></table></div>}
    {data && <div className="table-footer">
      <span>{data.total} orders · page {Math.floor(offset / PAGE) + 1} of {Math.max(1, Math.ceil(data.total / PAGE))}
        {' '}· net profit includes allocated fees, advertising and expenses.</span>
      <span className="inline-actions">
        <button type="button" className="secondary-button" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>Previous</button>
        <button type="button" className="secondary-button" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
      </span></div>}
  </section>;
}
