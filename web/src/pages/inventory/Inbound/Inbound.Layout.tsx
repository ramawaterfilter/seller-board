import { Text } from '../../../components/atoms';
import { Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { useApiGet } from '../../../hooks/useApiGet';
import { percent } from '../../../utils/format';
import type { InboundProps, Shipment } from './Inbound.Types';

/* Inbound shipments (WP-15, SCR-063): shipped purchase orders until closed, with per-line
   discrepancies between shipped and received units. */
const COLUMNS: DataColumn<Shipment>[] = [
  { key: 'order', header: 'Order', rowHeader: true, cell: po => <>{po.number}<Text block tone="muted" size="xs">{po.supplier}</Text></> },
  { key: 'warehouse', header: 'Warehouse', cell: po => po.warehouse },
  { key: 'expected', header: 'Expected', cell: po => po.expected_on ?? '—' },
  { key: 'shipped', header: 'Shipped', align: 'right', cell: po => po.shipped_units },
  { key: 'received', header: 'Received', align: 'right', cell: po => po.received_units },
  { key: 'pct', header: '% received', align: 'right', cell: po => percent(po.pct_received, 1) },
  { key: 'discrepancies', header: 'Discrepancies', cell: po => {
    const off = po.lines.filter(l => l.discrepancy);
    return off.length ? off.map(l => <Text key={l.id} block size="xs">{l.sku}: {l.discrepancy! > 0 ? '+' : ''}{l.discrepancy}</Text>)
      : <Text size="xs">{po.status === 'received' ? 'None' : 'Receiving'}</Text>;
  } },
];

export function Inbound({ workspace, preview, onSessionExpired }: InboundProps) {
  const list = useApiGet<{ items: Shipment[] }>(preview || !workspace ? null : '/inventory/shipments', workspace, onSessionExpired);
  if (preview) return <Panel title="Inbound shipments"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory" /></Panel>;
  return <Panel title="Inbound shipments" flush>
    {list.error && <div className="px-4 pb-4 sm:px-5"><ErrorState message={list.error} retry={list.retry} /></div>}
    {(list.data || !list.error) && <DataTable caption="Inbound shipments" columns={COLUMNS} rows={list.data?.items ?? []} rowKey={po => po.id}
      loading={list.loading && !list.data} empty={{ title: 'Nothing inbound', detail: 'Shipped purchase orders appear here until closed' }} />}
  </Panel>;
}
