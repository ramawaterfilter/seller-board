import { useState } from 'react';
import { Download } from 'lucide-react';
import { Badge, Button, Text } from '../../../components/atoms';
import { Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { download } from '../../../utils/xlsx';
import type { DayStock, History, Recon, StockHistoryProps } from './StockHistory.Types';

/* Stock history and reconciliation (WP-15, SCR-064): open + received − shipped − removed ±
   adjustments against the reported close; a variance is shrinkage or a counting error. */
const DAILY: DataColumn<DayStock>[] = [
  { key: 'day', header: 'Day', rowHeader: true, cell: s => s.day },
  { key: 'available', header: 'Available', align: 'right', cell: s => (s.available === 0 ? '0 · out of stock' : s.available) },
  { key: 'reserved', header: 'Reserved', align: 'right', cell: s => s.reserved },
];

export function StockHistory({ workspace, preview, onSessionExpired }: StockHistoryProps) {
  const { filter } = useReportFilter();
  const [pick, setPick] = useState<Recon | null>(null);
  const extra: Record<string, string> = pick ? { warehouse: pick.warehouse_id, variant: pick.variant_id } : {};
  const body = useApiGet<History>(
    preview || !workspace ? null : profitPath('history', filter, extra).replace('/profit/', '/inventory/'), workspace, onSessionExpired);
  if (preview) return <Panel title="Stock reconciliation"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory" /></Panel>;
  const data = body.data;
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `stock-reconciliation-${data.from}-${data.to}`, 'Reconciliation', [
      ['Warehouse', 'SKU', 'Open', 'Received', 'Shipped', 'Removed', 'Adjustments', 'Close (calculated)', 'Close (reported)', 'Variance', 'Status'],
      ...data.items.map(r => [r.warehouse, r.sku, r.open, r.received, r.shipped, r.removed, r.adjust, r.close_calc,
        r.close_reported, r.variance, r.status])]);
  }
  const columns: DataColumn<Recon>[] = [
    { key: 'product', header: 'Product', rowHeader: true, cell: r => <>{r.title}<Text block tone="muted" size="xs" mono>{r.sku}</Text></> },
    { key: 'warehouse', header: 'Warehouse', cell: r => <Text size="xs">{r.warehouse}</Text> },
    { key: 'open', header: 'Open', align: 'right', cell: r => r.open },
    { key: 'received', header: 'Received', align: 'right', cell: r => r.received },
    { key: 'shipped', header: 'Shipped', align: 'right', cell: r => r.shipped },
    { key: 'removed', header: 'Removed', align: 'right', cell: r => r.removed },
    { key: 'adjust', header: 'Adjust', align: 'right', cell: r => r.adjust },
    { key: 'calc', header: 'Close calc.', align: 'right', cell: r => r.close_calc },
    { key: 'reported', header: 'Close reported', align: 'right', cell: r => r.close_reported ?? '—' },
    { key: 'variance', header: 'Variance', align: 'right', cell: r => (r.status === 'BALANCED' ? <Badge tone="success" label="Balanced" />
      : r.status === 'UNKNOWN' ? '—' : <Badge tone="warning" label={`${r.variance! > 0 ? '+' : ''}${r.variance} shrinkage or error`} />) },
    { key: 'daily', header: <span className="sr-only">Daily stock</span>, cell: r => <Button variant="secondary"
      aria-pressed={pick?.variant_id === r.variant_id && pick.warehouse_id === r.warehouse_id}
      aria-label={`Daily stock for ${r.sku} in ${r.warehouse}`} onClick={() => setPick(r)}>Daily</Button> },
  ];

  return <div className="flex flex-col gap-4">
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    <Panel title="Stock reconciliation" description={data && `${data.from} to ${data.to}`} flush
      actions={<div className="flex gap-2">{(['csv', 'xlsx'] as const).map(k => <Button key={k} variant="secondary" disabled={!data?.items.length}
        icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs(k)}>{k.toUpperCase()}</Button>)}</div>}>
      {(data || body.loading) && <DataTable caption="Open + received − shipped − removed ± adjustments vs reported close"
        columns={columns} rows={data?.items ?? []} rowKey={r => `${r.warehouse_id}-${r.variant_id}`} loading={body.loading && !data}
        empty={{ title: 'No stock movements', detail: 'Stock counts and movements in this period appear here' }} />}
    </Panel>
    {pick && data && data.series.length > 0 && <Panel title={`Daily stock · ${pick.sku} · ${pick.warehouse}`} flush>
      <DataTable caption="Daily closing stock" columns={DAILY} rows={[...data.series].reverse().slice(0, 120)} rowKey={s => s.day} />
    </Panel>}
  </div>;
}
