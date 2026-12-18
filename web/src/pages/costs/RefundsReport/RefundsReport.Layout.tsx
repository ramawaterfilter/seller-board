import { MoneyText, Select, Text } from '../../../components/atoms';
import { Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { percent } from '../../../utils/format';
import { useRunner } from '../../../hooks/useRunner';
import type { RefundItem, RefundsData, RefundsReportProps, StoreSetting } from './RefundsReport.Types';

/* Refunds report (SCR-034, CALC-009 / CALC-082, replica M11a): unit-based refund rates, COGS
   restored vs unsellable loss, and the per-store refund settings. The API does every calculation. */
const CONDITION: Record<string, string> = { SELLABLE: 'Restocked', UNSELLABLE: 'Unsellable', PENDING: 'Pending (counted unsellable)',
  UNKNOWN: 'Unknown (counted unsellable)' };
const money = (key: string, header: string, pick: (r: RefundItem) => RefundItem['unit_cost']): DataColumn<RefundItem> =>
  ({ key, header, align: 'right', cell: r => <MoneyText value={pick(r)} /> });
const LINES: DataColumn<RefundItem>[] = [
  { key: 'order', header: 'Order', rowHeader: true, cell: r => <>{r.order_ref ?? '—'}<Text block tone="muted" size="xs">{r.store}{r.sku ? ` · ${r.sku}` : ''}</Text></> },
  { key: 'booked', header: 'Booked', cell: r => r.day, className: 'whitespace-nowrap' },
  { key: 'return', header: 'Return', cell: r => <>{CONDITION[r.condition] ?? r.condition}{r.reason ? <Text block tone="muted" size="xs">{r.reason}</Text> : null}</> },
  { key: 'units', header: 'Units', align: 'right', cell: r => r.qty },
  money('principal', 'Refund principal', r => r.principal),
  money('shipping', 'Shipping', r => r.shipping),
  money('unit-cost', 'Unit cost', r => r.unit_cost),
  money('cogs-restored', 'COGS restored', r => r.cogs_restored),
  money('unsellable-loss', 'Unsellable loss', r => r.unsellable_loss),
];

export function RefundsReport(p: RefundsReportProps) {
  const { filter } = useReportFilter();
  const data = useApiGet<RefundsData>(p.preview || !p.workspace ? null : profitPath('refunds-report', filter), p.workspace, p.onSessionExpired);
  const stores = useApiGet<{ stores: StoreSetting[] }>(p.preview || !p.workspace ? null : '/stores', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { data.retry(); stores.retry(); });
  if (p.preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to manage product costs." />;

  const d = data.data;
  const save = (s: StoreSetting, patch: Partial<Pick<StoreSetting, 'refund_booking' | 'refunded_cogs_policy'>>) => void run(() =>
    send('PUT', `/stores/${s.id}/refund-settings`, p.workspace, p.csrf, { revision: s.revision, refund_booking: s.refund_booking,
      refunded_cogs_policy: s.refunded_cogs_policy, ...patch }));
  const settings: DataColumn<StoreSetting>[] = [
    { key: 'store', header: 'Store', rowHeader: true, cell: s => s.name },
    { key: 'booking', header: 'Book refunds in the month of', cell: s => <Select aria-label={`Booking for ${s.name}`} disabled={p.readOnly || busy}
      value={s.refund_booking} onChange={e => save(s, { refund_booking: e.target.value })}>
      <option value="refund_date">The refund</option><option value="order_date">The original order</option></Select> },
    { key: 'policy', header: 'Give COGS back for', cell: s => <Select aria-label={`COGS policy for ${s.name}`} disabled={p.readOnly || busy}
      value={s.refunded_cogs_policy} onChange={e => save(s, { refunded_cogs_policy: e.target.value })}>
      <option value="only_restocked">Restocked returns only</option><option value="zero_for_all">Every refunded item</option></Select> },
  ];

  return <div className="flex flex-col gap-4">
    {(error || data.error || stores.error) && <ErrorState message={error || data.error || stores.error!}
      retry={error ? undefined : () => { data.retry(); stores.retry(); }} />}
    {d && <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Refund rates">
      <StatCard label="% refunds (units)" value={percent(d.units.pct_refunds)} detail={`${d.units.returned} of ${d.units.sold} units`} />
      <StatCard label="Sellable returns" value={percent(d.units.sellable_pct)} detail={`${d.units.sellable} restocked`} />
      {d.totals.map(t => <StatCard key={t.currency} label={`Refunded · ${t.currency}`} value={<MoneyText value={t.refunded} />}
        detail={<>COGS restored <MoneyText value={t.cogs_restored} /> · unsellable loss <MoneyText value={t.unsellable_loss} /></>} />)}
    </section>}
    <Panel title="Refunds" flush footer="A restocked return gives its cost back to stock; an unsellable or pending one keeps its cost as a loss (less any recovery share set on the product).">
      <DataTable caption="Refund lines" columns={LINES} rows={d?.items ?? []} rowKey={r => r.id} loading={data.loading && !d}
        empty={{ title: 'No refunds in this period', detail: 'Refunds appear here by their booking day.' }} />
    </Panel>
    <Panel title="Refund settings per store" flush>
      <DataTable caption="Refund settings" columns={settings} rows={(stores.data?.stores ?? []).filter(s => s.channel !== 'b2b')} rowKey={s => s.id}
        loading={stores.loading && !stores.data} empty={{ title: 'No stores' }} />
    </Panel>
  </div>;
}
