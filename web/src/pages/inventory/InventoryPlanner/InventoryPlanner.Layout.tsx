import { useState } from 'react';
import Decimal from 'decimal.js';
import { Download, Settings2 } from 'lucide-react';
import { Badge, Button, IconButton, MoneyText, Select, Text, type BadgeTone } from '../../../components/atoms';
import { Field, Notice, Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type MoneyValue } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { download, type XlsxCell } from '../../../utils/xlsx';
import type { InventoryPlannerProps, PlanRow, Planner } from './InventoryPlanner.Types';

/* Inventory planner (WP-15, SCR-060). Units are whole numbers; velocity, cover and money come
   from /api/v1/inventory as decimal strings; missing cost or price stays "—". */
const STATUS: Record<string, [string, BadgeTone]> = {
  REORDER_NOW: ['Reorder now', 'danger'], REORDER_SOON: ['Reorder soon', 'warning'], OK: ['OK', 'success'],
  NO_SALES: ['No recent sales', 'neutral'],
};
const fixed = (v: string | null, dp = 1) => (v === null ? '—'
  : new Decimal(v).toDecimalPlaces(dp, Decimal.ROUND_HALF_EVEN).toFixed(dp));
const cash = (v: MoneyValue | null): XlsxCell => (v ? { num: v.amount } : null);

export function InventoryPlanner({ workspace, preview, onSessionExpired, onOpenSettings }: InventoryPlannerProps) {
  const { filter } = useReportFilter();
  const [warehouse, setWarehouse] = useState('');
  const body = useApiGet<Planner>(preview || !workspace ? null : profitPath('planner', filter, { warehouse })
    .replace('/profit/', '/inventory/'), workspace, onSessionExpired);
  if (preview) return <Panel title="Inventory planner"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory" /></Panel>;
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
  const columns: DataColumn<PlanRow>[] = [
    { key: 'product', header: 'Product', rowHeader: true,
      cell: r => <>{r.title}<Text block tone="muted" size="xs" mono>{r.sku}</Text></> },
    { key: 'warehouse', header: 'Warehouse', cell: r => <Text size="xs">{r.warehouse}</Text> },
    { key: 'available', header: 'Available', align: 'right',
      cell: r => <>{r.available}<Text block tone="muted" size="xs">+{r.reserved} reserved</Text></> },
    { key: 'incoming', header: 'Incoming · ordered', align: 'right', cell: r => `${r.incoming} · ${r.ordered}` },
    { key: 'velocity', header: 'Velocity / day', align: 'right', cell: r => fixed(r.velocity, 2) },
    { key: 'cover', header: 'Days of cover', align: 'right', cell: r => fixed(r.days_of_cover) },
    { key: 'next', header: 'Next order in', align: 'right',
      cell: r => (r.days_until_next_order === null ? '—' : `${fixed(r.days_until_next_order, 0)} days`) },
    { key: 'reorder', header: 'Reorder', align: 'right',
      cell: r => <>{r.reorder_qty || '—'}<Text block tone="muted" size="xs">lead {r.lead_days} d</Text></> },
    { key: 'value', header: 'Stock value', align: 'right', cell: r => <MoneyText value={r.stock_value} /> },
    { key: 'missed', header: 'Missed profit', align: 'right', cell: r => <><MoneyText value={r.missed_profit} />
      {r.oos_days_90 > 0 && <Text block tone="muted" size="xs">{r.oos_days_90} days out</Text>}</> },
    { key: 'status', header: 'Status', cell: r => <Badge tone={STATUS[r.status][1]} label={STATUS[r.status][0]} /> },
    { key: 'settings', header: <span className="sr-only">Settings</span>, cell: r => <IconButton
      label={`Planning settings for ${r.sku}`} icon={<Settings2 size={16} aria-hidden="true" />}
      onClick={() => onOpenSettings(r.variant_id)} /> },
  ];

  return <div className="flex flex-col gap-4">
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {data && <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Inventory totals">
      <StatCard label="Stock value at cost" value={<MoneyText value={data.totals.stock_value} />} />
      <StatCard label="Funds needed to reorder" value={<MoneyText value={data.totals.funds_needed} />} />
      <StatCard label="Missed profit · 90 days" value={<MoneyText value={data.totals.missed_profit} />} />
      <StatCard label="Reorder now" value={data.totals.reorder_now} />
    </section>}
    <Panel title="Inventory planner" flush
      actions={<>
        <Field label="Warehouse">{c => <Select {...c} value={warehouse} onChange={e => setWarehouse(e.target.value)}>
          <option value="">All warehouses</option>
          {(data?.warehouses ?? []).map(w => <option key={w.id} value={w.id}>{w.code} · {w.name}</option>)}</Select>}</Field>
        <div className="flex gap-2">{(['csv', 'xlsx'] as const).map(k => <Button key={k} variant="secondary" disabled={!data?.items.length}
          icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs(k)}>{k.toUpperCase()}</Button>)}</div>
      </>}
      footer="Velocity weights 3/7/30/60/180-day windows, stock-out days excluded. Next order in = days of cover − (manufacturing + shipping + buffer). Reorder rounds up to carton and MOQ.">
      {stale && <Notice tone="warning" className="mx-4 mb-4 sm:mx-5">Some stock counts are older than two days: planning uses the latest count</Notice>}
      {(data || body.loading) && <DataTable caption={`Inventory planner as of ${data?.as_of ?? '—'}, ${data?.currency ?? ''}`}
        columns={columns} rows={data?.items ?? []} rowKey={r => `${r.warehouse_id}-${r.variant_id}`} loading={body.loading && !data}
        empty={{ title: 'No stock records', detail: 'Connect a stock source or add warehouses' }} />}
    </Panel>
  </div>;
}
