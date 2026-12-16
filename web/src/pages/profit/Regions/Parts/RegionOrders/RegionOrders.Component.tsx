import { MoneyText, Text } from '../../../../../components/atoms';
import { DataTable, type DataColumn } from '../../../../../components/organisms';
import { ErrorState } from '../../../../../components/templates';
import { When } from '../../../../../components/ui/When';
import { profitPath, type OrderItem, type OrderItems } from '../../../../../services/profit';
import { useApiGet } from '../../../../../hooks/useApiGet';
import { useReportFilter } from '../../../../../hooks/useReportFilter';
import { regionName } from '../../../../../utils/geo';
import type { RegionOrdersProps } from './RegionOrders.Types';

/* The latest 20 orders shipped to one region, under its row in the regional totals (SCR-014). */
const COLUMNS: DataColumn<OrderItem>[] = [
  { key: 'order', header: 'Order', rowHeader: true, cell: o => o.order_ref },
  { key: 'placed', header: 'Placed', cell: o => (o.timezone ? <When value={o.placed_at} tz={o.timezone} /> : '—') },
  { key: 'sales', header: 'Sales incl. tax', align: 'right', cell: o => <MoneyText value={o.metrics.sales} /> },
  { key: 'net', header: 'Net profit', align: 'right', cell: o => <MoneyText value={o.metrics.net_profit} /> },
];

export function RegionOrders({ workspace, onSessionExpired, region }: RegionOrdersProps) {
  const { filter } = useReportFilter();
  const orders = useApiGet<OrderItems>(profitPath('order-items', filter, { region, limit: '20' }), workspace, onSessionExpired);
  if (orders.error) return <ErrorState message={orders.error} retry={orders.retry} />;
  if (!orders.data) return <div role="status"><Text size="xs" tone="muted">Loading orders…</Text></div>;
  return <div className="flex flex-col gap-2">
    <DataTable caption={`Orders shipped to ${regionName(region)}`} columns={COLUMNS} rows={orders.data.items} rowKey={o => o.order_id} />
    <Text size="xs" tone="muted">{orders.data.total > 20 ? `Latest 20 of ${orders.data.total} orders` : `${orders.data.total} orders`}
      {' '}· Order items lists every order with search and paging</Text></div>;
}
