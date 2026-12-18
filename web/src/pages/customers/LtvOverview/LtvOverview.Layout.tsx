import { useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { Button, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type MoneyValue } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { multiple, percent } from '../../../utils/format';
import { download, type XlsxCell } from '../../../utils/xlsx';
import type { Buyer, Ltv, LtvOverviewProps, ProductWindows } from './LtvOverview.Types';

/* LTV overview (WP-14, SCR-050). Buyers are pseudonyms (market + hashed id); no names or contact
   data exist. Windows older than the history are labelled; CAC uses all advertising because
   attribution is out of scope (v0.3). */
const WINDOWS: [string, string][] = [['current', 'Current reporting dates'], ['3', 'Trailing 3 months'],
  ['6', 'Trailing 6 months'], ['12', 'Trailing 12 months'], ['24', 'Trailing 24 months'], ['36', 'Trailing 36 months'],
  ['48', 'Trailing 48 months']];
const number = (v: string | null) => (v === null ? '—' : new Decimal(v).toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2));
const money = (v: MoneyValue | null): XlsxCell => (v ? { num: v.amount } : null);
const BUYERS: DataColumn<Buyer>[] = [
  { key: 'buyer', header: 'Buyer / source', rowHeader: true, cell: b => <>{b.buyer}
    <Text block tone="muted" size="xs">{b.store} · {b.label === 'REPEAT_ORDERS' ? 'Repeat orders' : 'Single order'}</Text></> },
  { key: 'orders', header: 'Orders', align: 'right', cell: b => b.orders },
  { key: 'units', header: 'Net units', align: 'right', cell: b => b.units },
  { key: 'sales', header: 'Sales ex tax', align: 'right', cell: b => <MoneyText value={b.sales} /> },
  { key: 'profit', header: 'Net profit', align: 'right', cell: b => <MoneyText value={b.profit} /> },
  { key: 'dates', header: 'First / last purchase', cell: b => <Text size="xs">{b.first_purchase}<Text block size="xs">{b.last_purchase}</Text></Text> },
];

export function LtvOverview({ workspace, preview, onSessionExpired }: LtvOverviewProps) {
  const { filter } = useReportFilter();
  const [windowKey, setWindow] = useState('current');
  const [products, setProducts] = useState<'short' | 'long'>('short');
  const body = useApiGet<Ltv>(preview || !workspace ? null
    : profitPath('ltv', filter, { window: windowKey, products }).replace('/profit/', '/customers/'), workspace, onSessionExpired);
  if (preview) return <Panel title="Customer lifetime value"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load customer economics" /></Panel>;
  const data = body.data;
  const k = data?.kpis;
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `customers-${data.from}-${data.to}`, 'Customers', [
      ['Buyer', 'Market', 'Store', 'Orders', 'Net units', 'Sales ex tax', 'Net profit', 'First purchase', 'Last purchase', 'Label', 'Currency'],
      ...data.buyers.map(b => [b.buyer, b.market, b.store, b.orders, b.units, money(b.sales), money(b.profit),
        b.first_purchase, b.last_purchase, b.label, data.currency])]);
  }
  const productColumns: DataColumn<ProductWindows>[] = [
    { key: 'product', header: 'Product', rowHeader: true, cell: p => <>{p.label ?? 'Unmapped SKU'}
      {p.sku && <Text block tone="muted" size="xs" mono>{p.sku}</Text>}</> },
    ...(data?.product_windows ?? []).map((w): DataColumn<ProductWindows> => ({ key: w, header: `${w} months`, cell: p => {
      const v = p.windows[w];
      return v ? <Text size="xs"><MoneyText value={v.sales_per_buyer} /> sales / buyer
        <Text block size="xs">{number(v.units_per_buyer)} units · {number(v.orders_per_buyer)} orders / buyer</Text>
        <Text block size="xs"><MoneyText value={v.profit_per_buyer} /> profit / buyer</Text>
        {v.incomplete_history && <Text block tone="muted" size="xs">Incomplete history</Text>}</Text> : '—';
    } })),
  ];

  return <div className="flex flex-col gap-4">
    <Panel title="Customer lifetime value" flush
      description={data && <>{data.from} to {data.to} · {data.currency}
        {data.history_incomplete && <> · <Text weight="medium">History starts {data.history_from ?? 'later'}</Text>: this window is not fully covered</>}
        {data.unknown_buyer_orders > 0 && <> · {data.unknown_buyer_orders} orders without a buyer identity are left out</>}
        {data.flags.includes('FX_MISSING') && <> · FX rate missing: affected amounts unavailable</>}</>}
      actions={<>
        <Field label="Analysis window">{c => <Select {...c} value={windowKey} onChange={e => setWindow(e.target.value)}>
          {WINDOWS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</Select>}</Field>
        <Field label="Product window comparison">{c => <Select {...c} value={products}
          onChange={e => setProducts(e.target.value as 'short' | 'long')}>
          <option value="short">3 / 6 / 12 / 24 months</option><option value="long">12 / 24 / 36 / 48 months</option></Select>}</Field>
        <div className="flex gap-2">{(['csv', 'xlsx'] as const).map(x => <Button key={x} variant="secondary" disabled={!data?.buyers.length}
          icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs(x)}>{x.toUpperCase()}</Button>)}</div>
      </>} />
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {body.loading && !data && <div role="status"><Text tone="muted">Loading customers…</Text></div>}
    {k && <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Trailing customer value">
      <StatCard label="Customers" value={k.customers} />
      <StatCard label="New customers" value={k.new_customers} />
      <StatCard label="Sales / customer · ex tax" value={<MoneyText value={k.sales_per_customer} />} />
      <StatCard label="Units / customer" value={number(k.units_per_customer)} />
      <StatCard label="Orders / customer" value={number(k.orders_per_customer)} />
      <StatCard label="Net profit / customer" value={<MoneyText value={k.profit_per_customer} />} />
      <StatCard label="Repurchase rate" value={percent(k.repurchase_rate)} />
      <StatCard label="Days between orders" value={number(k.avg_days_between_orders)} />
      <StatCard label="CAC · all advertising" value={<MoneyText value={k.cac} />} />
      <StatCard label="ROAS" value={multiple(k.roas)} />
      <StatCard label="POAS" value={multiple(k.poas)} />
    </section>}
    {data && <Panel title={`Buyers · top ${data.buyers.length} of ${data.buyer_total} by sales`} flush>
      <DataTable caption="Buyers by sales" columns={BUYERS} rows={data.buyers} rowKey={b => b.buyer}
        empty={{ title: 'No identified buyers in this window', detail: 'Orders without a buyer identity are not attributed' }} />
    </Panel>}
    {data && data.products.length > 0 && <Panel title="Product value by trailing window" flush>
      <DataTable caption="Value per buyer of each product, by trailing window" columns={productColumns} rows={data.products} rowKey={p => p.key} />
    </Panel>}
  </div>;
}
