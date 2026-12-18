import { useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { Button, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type MoneyValue } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { percent } from '../../../utils/format';
import { download, type XlsxCell } from '../../../utils/xlsx';
import type { Brand, Repeat, RepeatCustomersProps } from './RepeatCustomers.Types';

/* Repeat customers (WP-14, SCR-052): repeat orders per brand, never called subscriptions (REQ-172). */
const WINDOWS: [string, string][] = [['current', 'Current reporting dates'], ['3', 'Trailing 3 months'],
  ['6', 'Trailing 6 months'], ['12', 'Trailing 12 months'], ['24', 'Trailing 24 months'], ['36', 'Trailing 36 months'],
  ['48', 'Trailing 48 months']];
const number = (v: string | null) => (v === null ? '—' : new Decimal(v).toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2));
const money = (v: MoneyValue | null): XlsxCell => (v ? { num: v.amount } : null);
const COLUMNS: DataColumn<Brand>[] = [
  { key: 'brand', header: 'Brand', rowHeader: true, cell: b => b.brand },
  { key: 'buyers', header: 'Buyers', align: 'right', cell: b => b.buyers },
  { key: 'repeat', header: 'Repeat buyers', align: 'right', cell: b => b.repeat_buyers },
  { key: 'rate', header: 'Repeat rate', align: 'right', cell: b => percent(b.repeat_rate) },
  { key: 'orders', header: 'Orders per repeat buyer', align: 'right', cell: b => number(b.orders_per_repeat_buyer) },
  { key: 'sales', header: 'Repeat sales ex tax', align: 'right', cell: b => <MoneyText value={b.repeat_sales} /> },
  { key: 'share', header: 'Repeat share of sales', align: 'right', cell: b => percent(b.repeat_share) },
];

export function RepeatCustomers({ workspace, preview, onSessionExpired }: RepeatCustomersProps) {
  const { filter } = useReportFilter();
  const [windowKey, setWindow] = useState('current');
  const body = useApiGet<Repeat>(preview || !workspace ? null
    : profitPath('repeat', filter, { window: windowKey }).replace('/profit/', '/customers/'), workspace, onSessionExpired);
  if (preview) return <Panel title="Repeat customers by brand"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load customer economics" /></Panel>;
  const data = body.data;
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `repeat-customers-${data.from}-${data.to}`, 'Repeat customers', [
      ['Brand', 'Buyers', 'Repeat buyers', 'Repeat rate', 'Orders per repeat buyer', 'Sales ex tax', 'Repeat sales ex tax', 'Repeat share', 'Currency'],
      ...data.brands.map(b => [b.brand, b.buyers, b.repeat_buyers, b.repeat_rate ? { num: b.repeat_rate } : null,
        b.orders_per_repeat_buyer ? { num: b.orders_per_repeat_buyer } : null, money(b.sales), money(b.repeat_sales),
        b.repeat_share ? { num: b.repeat_share } : null, data.currency])]);
  }
  return <Panel title="Repeat customers by brand" flush
    description={data && <>{data.from} to {data.to} · {data.currency}
      {data.history_incomplete && <> · <Text weight="medium">History starts {data.history_from ?? 'later'}</Text>: this window is not fully covered</>}
      {data.unknown_buyer_orders > 0 && <> · {data.unknown_buyer_orders} orders without a buyer identity are left out</>}
      {data.flags.includes('FX_MISSING') && <> · FX rate missing: affected amounts unavailable</>}</>}
    actions={<>
      <Field label="Analysis window">{c => <Select {...c} value={windowKey} onChange={e => setWindow(e.target.value)}>
        {WINDOWS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</Select>}</Field>
      <div className="flex gap-2">{(['csv', 'xlsx'] as const).map(k => <Button key={k} variant="secondary" disabled={!data?.brands.length}
        icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs(k)}>{k.toUpperCase()}</Button>)}</div>
    </>}
    footer="Repeat buyers placed two or more orders in the window; repeat sales are each buyer's second and later orders. These are repeat orders, not subscriptions: no subscription contract source is connected.">
    {body.error && <div className="px-4 pb-4 sm:px-5"><ErrorState message={body.error} retry={body.retry} /></div>}
    {(data || body.loading) && <DataTable caption="Repeat customers by brand" columns={COLUMNS} rows={data?.brands ?? []}
      rowKey={b => b.brand} loading={body.loading && !data}
      empty={{ title: 'No identified buyers in this window', detail: 'Try a longer analysis window; orders without a buyer identity are not counted' }} />}
  </Panel>;
}
