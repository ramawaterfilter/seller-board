import { useMemo, useState, type ReactNode } from 'react';
import { CircleHelp, Download } from 'lucide-react';
import { Badge, Button, Checkbox, IconButton, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Flags, MorePopover, Notice, Panel, StatCard } from '../../../components/molecules';
import { MetricLine, MetricTile, type MetricTileTone } from '../../../components/molecules/MetricTile';
import { TargetRule, type ProgressItem } from '../../../components/molecules/TargetRule';
import { DataTable, Dialog, LineageButton, PAGE_SIZES, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type Metrics, type ProductRow, type Products, type Summary, type Tile, type Tiles } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { PERIODS, type ReportFilter } from '../../../utils/reportFilter';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { multiple, percent, signedPercent } from '../../../utils/format';
import { channelLabel } from '../../../utils/channel';
import { download, type XlsxCell } from '../../../utils/xlsx';
import type { MetricColumn, OverviewProps } from './Overview.Types';

/* Business overview (SCR-120 / SCR-010 / SCR-016 / SCR-090): KPI strip, period tiles with
   the "More · P&L" popover (SCR-011) and the product performance table. Every number is a
   server value (/api/v1/profit/*); this screen performs no money arithmetic. */

const TILE_LABELS: Record<Tile['key'], string> = {
  today: 'Today', yesterday: 'Yesterday', mtd: 'Month to date', forecast: 'This month · forecast',
  last_month: 'Last month',
};
const TILE_TONES: Record<Tile['key'], MetricTileTone> = {
  today: 'today', yesterday: 'yesterday', mtd: 'mtd', forecast: 'forecast', last_month: 'lastmonth',
};
const GROUPS: [string, string][] = [['sku', 'Product / SKU'], ['store', 'Store / account'],
  ['entity', 'Entity'], ['channel', 'Sales channel']];
const COLUMNS: MetricColumn[] = [
  { id: 'units', label: 'Net units', cell: m => m.units, csv: m => String(m.units) },
  { id: 'returned', label: 'Returned quantity', cell: m => m.returned_units, csv: m => String(m.returned_units) },
  { id: 'sales', label: 'Sales incl. tax', cell: m => <MoneyText value={m.sales} />, csv: m => m.sales?.amount ?? '' },
  { id: 'ad_cost', label: 'Advertising cost', cell: m => <MoneyText value={m.ad_cost} />, csv: m => m.ad_cost?.amount ?? '' },
  { id: 'gross_profit', label: 'Gross profit', cell: m => <MoneyText value={m.gross_profit} />, csv: m => m.gross_profit?.amount ?? '' },
  { id: 'net_profit', label: 'Net profit', cell: m => <MoneyText value={m.net_profit} />, csv: m => m.net_profit?.amount ?? '' },
  { id: 'gp_margin', label: 'Gross margin · ex. tax', cell: m => percent(m.gp_margin), csv: m => m.gp_margin ?? '' },
  { id: 'roi', label: 'ROI', cell: m => percent(m.roi), csv: m => m.roi ?? '' },
];
// SCR-131 MTD target progress for the shared filters (same query as the Targets screen).
const progressPath = (f: ReportFilter) => `/targets/progress?${new URLSearchParams({
  period: 'mtd', entity: f.entity === 'consolidated' ? '' : f.entity, channel: f.channel })}`;

/** Label / value pairs (popover P&L, figure details). */
function Pairs({ items }: { items: [string, ReactNode][] }) {
  return <dl className="m-0 grid grid-cols-2 gap-x-4 gap-y-2">{items.map(([k, v]) => <div key={k} className="contents">
    <dt><Text size="xs" tone="muted">{k}</Text></dt><dd className="m-0 text-right"><Text size="xs" tabular>{v}</Text></dd></div>)}</dl>;
}

export function Overview({ workspace, preview, onSessionExpired, lockedChannel }: OverviewProps) {
  const { filter: base, setFilter } = useReportFilter();
  const filter = lockedChannel ? { ...base, channel: lockedChannel === 'all' ? '' : lockedChannel } : base;
  const [groupBy, setGroupBy] = useState('sku');
  const [search, setSearch] = useState('');
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(20);
  const [detail, setDetail] = useState<{ label: string; metrics: Metrics } | null>(null);
  const live = !preview && workspace;
  const summary = useApiGet<Summary>(live ? profitPath('summary', filter) : null, workspace, onSessionExpired);
  const tiles = useApiGet<Tiles>(live ? profitPath('tiles', filter) : null, workspace, onSessionExpired);
  const products = useApiGet<Products>(live ? profitPath('products', filter, { group_by: groupBy }) : null,
    workspace, onSessionExpired);
  // SCR-131 target rule on the MTD tile; no rule (and no error) when no target is set.
  const progress = useApiGet<{ items: ProgressItem[] }>(live ? progressPath(filter) : null, workspace, onSessionExpired);
  const targetFor = (metric: string) => progress.data?.items.find(i => i.metric === metric);

  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (products.data?.items ?? []).filter(r => !needle
      || r.label.toLowerCase().includes(needle) || (r.sku ?? '').toLowerCase().includes(needle));
  }, [products.data, search]);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const shown = Math.min(page, pages - 1); // a filter change can shrink the list under the page
  const visible = COLUMNS.filter(c => !hidden.has(c.id));

  if (preview) return <Panel title="Business overview"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load profit figures from the reporting API" /></Panel>;

  const m = summary.data?.metrics;
  const currency = summary.data?.currency ?? '';
  const periodLabel = PERIODS.find(([key]) => key === filter.period)?.[1] ?? filter.period;
  const kpis: [string, ReactNode, string, string][] = m ? [
    ['Sales incl. tax', <MoneyText value={m.sales} />, 'Selected dates', 'sales'],
    ['Net profit', <Text tone="accent" size="lg"><MoneyText value={m.net_profit} /></Text>, 'After recorded costs', 'net_profit'],
    ['NP margin · ex. tax', percent(m.np_margin), 'Profit / ex-tax sales', 'np_margin'],
    ['Orders', m.orders, `${m.units} net units`, 'orders'],
    ['Blended ROAS', multiple(m.roas), 'Sales incl. tax / advertising', 'roas'],
    ['POAS', multiple(m.poas), 'Net profit / advertising', 'poas'],
    ['MER', multiple(m.mer), 'D2C only · B2B excluded', 'mer'],
  ] : [];

  function exportAs(kind: 'csv' | 'xlsx') {
    const cell = (v: string): XlsxCell => (/^-?\d+(\.\d+)?$/.test(v) ? { num: v } : v);
    download(kind, `product-performance-${summary.data?.from}-${summary.data?.to}`, 'Products', [
      ['Group', 'SKU', ...visible.map(c => c.label), 'Currency', 'Flags'],
      ...rows.map(r => [r.label, r.sku ?? '', ...visible.map(c => cell(c.csv(r.metrics))), currency, r.metrics.flags.join(' ')]),
    ]);
  }
  const toggleColumn = (id: string) => setHidden(prev => {
    const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next;
  });
  const columns: DataColumn<ProductRow>[] = [
    { key: 'group', header: GROUPS.find(([v]) => v === groupBy)?.[1], rowHeader: true,
      cell: r => <>{r.label}{r.sku && <Text block tone="muted" size="xs">{r.sku}</Text>}</> },
    ...visible.map((c): DataColumn<ProductRow> => ({ key: c.id, header: c.label, align: 'right', cell: r => c.cell(r.metrics) })),
    { key: 'flags', header: 'Flags', cell: r => <Flags flags={r.metrics.flags} /> },
  ];

  return <div className="flex flex-col gap-4">
    {summary.error && <ErrorState message={summary.error} retry={summary.retry} />}
    {summary.data && <Text as="p" tone="muted">
      {summary.data.from} to {summary.data.to} · {filter.channel ? channelLabel(filter.channel) : 'All channels'} · {periodLabel} · {currency}
      {' '}<Badge tone={m?.status === 'fresh' ? 'success' : 'warning'}
        label={m?.status === 'fresh' ? 'Complete' : 'Incomplete'} /> <Flags flags={m?.flags ?? []} /></Text>}
    {summary.data && !summary.data.stores.length && <EmptyState title="No stores in this view"
      detail="Your access, or the entity / channel / store filters, leave no store to report on" />}

    <section aria-label="Key figures" aria-busy={summary.loading} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {kpis.map(([label, value, hint, metric]) => <StatCard key={label} label={label} value={value} detail={hint}
        actions={<>
          <IconButton label={`Details for ${label}`} icon={<CircleHelp size={16} aria-hidden="true" />}
            onClick={() => m && setDetail({ label, metrics: m })} />
          <LineageButton metric={metric} label={label} /></>} />)}
      {summary.loading && !m && <div role="status"><Text size="xs" tone="muted">Loading figures…</Text></div>}
    </section>

    <Panel title="Period tiles" description={tiles.data
      && `Today is ${tiles.data.today} in the store timezone. Forecast is a monthly run rate, not a prediction`}>
      {tiles.error && <ErrorState message={tiles.error} retry={tiles.retry} />}
      {tiles.loading && !tiles.data && <div role="status"><Text tone="muted">Loading period tiles…</Text></div>}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">{(tiles.data?.tiles ?? []).map(tile => {
        const t = tile.metrics;
        return <MetricTile key={tile.key} title={TILE_LABELS[tile.key]} tone={TILE_TONES[tile.key]} meta={`${tile.from} – ${tile.to}`}
          label={`${TILE_LABELS[tile.key]} profit metrics`}
          actions={<>
            <MorePopover label="More · P&L"><Pairs items={[
              ['Net sales (ex tax)', <MoneyText value={t.net_sales} />], ['Cost of goods', <MoneyText value={t.cogs} />],
              ['Expenses', <MoneyText value={t.expenses} />], ['Gross margin', percent(t.gp_margin)], ['Net margin', percent(t.np_margin)],
              ['ROI', percent(t.roi)], ['TACOS', percent(t.tacos)],
              ['AOV', t.aov ? <MoneyText value={{ amount: t.aov, currency }} /> : '—'],
              ['ASP ex. tax', t.asp ? <MoneyText value={{ amount: t.asp, currency }} /> : '—'], ['% refunds (units)', percent(t.pct_refunds)],
            ]} /></MorePopover>
            {tile.key !== 'forecast' && <Button variant="secondary" onClick={() => setFilter({ period: tile.key, from: '', to: '' })}>
              View period</Button>}
          </>}>
          <MetricLine label="Sales incl. tax" value={<MoneyText value={t.sales} />}
            detail={tile.key === 'forecast' ? 'Run rate on elapsed days'
              : tile.sales_vs_prior ? `${signedPercent(tile.sales_vs_prior.pct)}${tile.prior ? ` vs ${tile.prior.from}–${tile.prior.to}` : ''}`
                : 'Comparison unavailable'}
            extra={tile.key === 'mtd' && <TargetRule item={targetFor('sales')} label="Sales" />} />
          {([['Orders', t.orders], ['Net units', t.units], ['Returned quantity', t.returned_units],
            ['Advertising cost', <MoneyText value={t.ad_cost} />], ['Blended ROAS', multiple(t.roas)],
            ['Gross profit', <MoneyText value={t.gross_profit} />]] as [string, ReactNode][]).map(([label, value]) =>
            <MetricLine key={label} variant="row" label={label} value={value} />)}
          <MetricLine variant="row" emphasis label="Net profit" value={<span className="inline-flex items-center gap-1">
            <MoneyText value={t.net_profit} />
            {tile.key !== 'forecast' && <LineageButton metric="net_profit" label={`Net profit · ${TILE_LABELS[tile.key]}`} period={tile.key} />}</span>}
            extra={tile.key === 'mtd' && <TargetRule item={targetFor('net_profit')} label="Net profit" />} />
          <Flags flags={t.flags} />
        </MetricTile>;
      })}</div>
    </Panel>

    <Panel title="Product performance" flush
      actions={<>
        <Field label="Search products">{control => <Input {...control} placeholder="Product or SKU" value={search}
          onChange={e => { setSearch(e.target.value); setPage(0); }} />}</Field>
        <Field label="Group by">{control => <Select {...control} value={groupBy} onChange={e => { setGroupBy(e.target.value); setPage(0); }}>
          {GROUPS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</Select>}</Field>
        {/* table tools wrap as one unit so XLSX never drops to a line of its own */}
        <div className="flex gap-2">
          <MorePopover label="Columns"><div role="group" aria-label="Visible columns" className="flex flex-col">
            {COLUMNS.map(c => <Checkbox key={c.id} label={c.label} checked={!hidden.has(c.id)} onChange={() => toggleColumn(c.id)} />)}
          </div></MorePopover>
          <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('csv')} disabled={!rows.length}>CSV</Button>
          <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('xlsx')} disabled={!rows.length}>XLSX</Button>
        </div>
      </>}
      footer={<div className="flex flex-wrap items-center justify-between gap-2">
        <span>{rows.length} groups · store-level fees and advertising are allocated by sales share; account-level adjustments stay in
          “Unallocated”</span>
        <span className="flex flex-wrap items-end gap-2">
          <span className="flex items-center gap-2">
            <Button variant="secondary" disabled={shown === 0} onClick={() => setPage(shown - 1)}>Previous</Button>
            <span className="whitespace-nowrap">Page {shown + 1} / {pages}</span>
            <Button variant="secondary" disabled={shown + 1 >= pages} onClick={() => setPage(shown + 1)}>Next</Button>
          </span>
          <Field label="Rows per page">{control => <Select {...control} value={pageSize}
            onChange={e => { setPageSize(Number(e.target.value)); setPage(0); }}>
            {PAGE_SIZES.map(n => <option key={n} value={n}>{n}</option>)}</Select>}</Field>
        </span></div>}>
      {products.error && <div className="px-4 pb-4"><ErrorState message={products.error} retry={products.retry} /></div>}
      <DataTable caption={`Product performance for ${periodLabel}`} columns={columns} rowKey={r => r.key} paginate={false}
        rows={rows.slice(shown * pageSize, (shown + 1) * pageSize)} loading={products.loading && !products.data}
        empty={{ title: 'No records match these filters', detail: 'Missing history is not a confirmed zero' }} />
    </Panel>

    <Notice>Amounts come from the reporting API in the selected reporting currency; missing costs or FX rates show “—” with a
      flag, never zero.</Notice>

    {detail && summary.data && <Dialog open title={detail.label} onClose={() => setDetail(null)}>
      <div className="flex flex-col gap-3 p-4">
        <Pairs items={[
          ['Period', `${summary.data.from} to ${summary.data.to}`], ['Currency', summary.data.currency],
          ['Status', detail.metrics.status === 'fresh' ? 'Complete' : 'Incomplete'],
          ['Flags', <>{<Flags flags={detail.metrics.flags} />}{!detail.metrics.flags.length && 'None'}</>],
          ['Stores', summary.data.stores.map(s => `${s.name} (${s.currency})`).join(', ') || '—'],
          ['FX rates used', summary.data.fx_rate_ids.length ? `${summary.data.fx_rate_ids.length} dated manual rates` : 'None (single currency)'],
          ['Data as of', summary.data.data_as_of ?? 'No source records'],
        ]} />
        <Text size="xs" tone="muted">Sources: ledger orders, refunds, fees and ad spend; COGS from cost batches effective on each order date</Text>
      </div>
    </Dialog>}
  </div>;
}
