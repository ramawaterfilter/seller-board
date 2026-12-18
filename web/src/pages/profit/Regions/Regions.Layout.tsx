import { useMemo, useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { Button, formatMoney, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { ToggleGroup } from '../../../components/molecules/ToggleGroup';
import { RegionTileMap, type MapTile, type TileHeat } from '../../../components/organisms/RegionTileMap';
import { ReportTable, type ReportColumn } from '../../../components/organisms/ReportTable';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath, type Metrics, type Regions as RegionsBody } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { GEOS, geoOf, regionName } from '../../../utils/geo';
import { download, type XlsxCell } from '../../../utils/xlsx';
import { RegionOrders } from './Parts/RegionOrders';
import type { MapMetric, RegionsProps, TotalsLine } from './Regions.Types';

/* Regional performance (SCR-014, CALC-111): ship-to regions as supplied by the source
   (Shopify shipping address; B2B place of supply). Missing geography stays "Unknown" and is
   never inferred from the store, currency or entity. Store-level costs are allocated to a
   store's regions by sales share so regions add up to the P&L. Tiles are an equal-area
   cartogram, not boundaries. */
const DETAIL_LABELS = { region: 'State / region', country: 'Country only', unknown: 'No destination supplied', export: 'B2B export (no Indian place of supply)' };

/** Tint from the absolute value against the map's largest magnitude (presentation only). */
function heatOf(value: Metrics['sales'], max: Decimal): TileHeat {
  if (value === null) return 'unavailable';
  const v = new Decimal(value.amount);
  if (v.isZero() || max.isZero()) return { level: 0, negative: false };
  const level = Math.min(4, Math.ceil(v.abs().dividedBy(max).times(4).toNumber())) as 1 | 2 | 3 | 4;
  return { level, negative: v.isNegative() };
}

export function Regions({ workspace, preview, onSessionExpired }: RegionsProps) {
  const { filter } = useReportFilter();
  const body = useApiGet<RegionsBody>(preview || !workspace ? null : profitPath('regions', filter), workspace, onSessionExpired);
  const [metric, setMetric] = useState<MapMetric>('sales');
  const [geo, setGeo] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const items = useMemo(() => body.data?.items ?? [], [body.data]);
  const geos = useMemo(() => {  // fixed order: India, US, UK, Europe
    const present = new Set(items.map(r => geoOf(r.key)));
    return Object.keys(GEOS).filter(g => present.has(g));
  }, [items]);
  const shown = geo && geos.includes(geo) ? geo : geos[0];
  const byKey = new Map(items.map(r => [r.key, r]));
  const max = items.filter(r => geoOf(r.key) === shown).reduce((m, r) => {
    const v = r.metrics[metric];
    return v ? Decimal.max(m, new Decimal(v.amount).abs()) : m;
  }, new Decimal(0));
  const outside = items.filter(r => !geoOf(r.key));

  if (preview) return <Panel title="Regional map"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load regional figures" /></Panel>;
  function exportAs(kind: 'csv' | 'xlsx') {
    const money = (v: Metrics['sales']): XlsxCell => (v ? { num: v.amount } : null);
    const rows: XlsxCell[][] = [['Region', 'Key', 'Geography detail', 'Orders', 'Net units', 'Sales incl. tax', 'Net profit', 'Currency'],
      ...items.map(r => [regionName(r.key), r.key, DETAIL_LABELS[r.detail], r.orders, r.metrics.units, money(r.metrics.sales),
        money(r.metrics.net_profit), body.data?.currency ?? '']),
      ...(body.data?.unallocated ? [['Unallocated (account level)', '', '', 0, 0, money(body.data.unallocated.sales),
        money(body.data.unallocated.net_profit), body.data.currency]] : [])];
    download(kind, `regions-${body.data?.from}-${body.data?.to}`, 'Regions', rows);
  }
  const toggle = (key: string) => setOpen(open === key ? null : key);
  const tiles: MapTile[] = shown ? Object.entries(GEOS[shown].tiles).map(([key, [c, r, name]]) => {
    const row = byKey.get(key);
    const value = row?.metrics[metric];
    return { key, col: c, row: r, code: key.split('-').pop()!, heat: row ? heatOf(value ?? null, max) : 'empty',
      label: `${name}: ${row ? (value ? formatMoney(value.amount, value.currency) ?? 'amount unavailable' : 'amount unavailable') : 'no matching records'}` };
  }) : [];

  const d = body.data;
  const lines: TotalsLine[] = [
    ...items.map(r => ({ key: r.key, kind: 'region' as const, region: r, orders: r.orders, units: r.metrics.units,
      sales: r.metrics.sales, net_profit: r.metrics.net_profit })),
    ...(d?.unallocated ? [{ key: 'unallocated', kind: 'unallocated' as const, orders: null, units: null,
      sales: d.unallocated.sales, net_profit: d.unallocated.net_profit }] : []),
    ...(d ? [{ key: 'total', kind: 'total' as const, orders: d.totals.orders, units: d.totals.units,
      sales: d.totals.sales, net_profit: d.totals.net_profit }] : []),
  ];
  const columns: ReportColumn<TotalsLine>[] = [
    { key: 'region', header: 'Region', rowHeader: true, cell: l => l.region
      ? <>{regionName(l.key)}<Text block tone="muted" size="xs">{l.key}</Text></>
      : l.kind === 'total' ? 'All regions' : 'Unallocated (account level)' },
    { key: 'detail', header: 'Geography detail', cell: l => <Text size="xs">{l.region
      ? <>{DETAIL_LABELS[l.region.detail]}{!geoOf(l.key) && ' · not on a map'}</>
      : l.kind === 'unallocated' ? 'Costs of stores without sales' : null}</Text> },
    { key: 'orders', header: 'Orders', align: 'right', cell: l => l.orders ?? '—' },
    { key: 'units', header: 'Net units', align: 'right', cell: l => l.units ?? '—' },
    { key: 'sales', header: 'Sales incl. tax', align: 'right', cell: l => <MoneyText value={l.sales} /> },
    { key: 'net', header: 'Net profit', align: 'right', cell: l => <MoneyText value={l.net_profit} /> },
    { key: 'open', header: <span className="sr-only">Region orders</span>, cell: l => l.region &&
      <Button variant="secondary" aria-expanded={open === l.key} aria-label={`View orders for ${regionName(l.key)}`}
        onClick={() => toggle(l.key)}>View orders</Button> },
  ];

  return <div className="flex flex-col gap-4">
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    <Panel title="Regional map"
      actions={<>
        {geos.length > 1 && <Field label="Map">{control => <Select {...control} value={shown} onChange={e => setGeo(e.target.value)}>
          {geos.map(g => <option key={g} value={g}>{GEOS[g].label}</option>)}</Select>}</Field>}
        <ToggleGroup label="Map metric" value={metric} onChange={setMetric} options={[['sales', 'Sales incl. tax'], ['net_profit', 'Net profit']]} />
        <div role="group" aria-label="Export" className="flex gap-2">
          <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('csv')} disabled={!items.length}>CSV</Button>
          <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => exportAs('xlsx')} disabled={!items.length}>XLSX</Button>
        </div>
      </>}>
      {body.loading && !d && <div role="status"><Text tone="muted">Loading regions…</Text></div>}
      {d && !items.length && <EmptyState title="No records in this period" detail="Missing history is not a confirmed zero" />}
      {shown && <RegionTileMap tiles={tiles} selected={open} onSelect={toggle} />}
      <Text as="p" size="xs" tone="muted">Colour intensity follows the absolute value; the second hue is negative, a dotted outline is
        unavailable and a dashed outline has no matching records. Tiles are equal-sized positions, not borders. Select a tile for its orders</Text>
    </Panel>
    <Panel title="All regional totals" flush footer={outside.length > 0
      && `${outside.length} row${outside.length === 1 ? '' : 's'} (country-only, unknown or unmapped) stay in this table and every export; no location is invented`}>
      <ReportTable caption={`Regional totals ${d?.from ?? ''} to ${d?.to ?? ''}`} columns={columns} rows={lines} rowKey={l => l.key}
        loading={body.loading && !d} rowTone={l => (l.kind === 'total' ? 'total' : undefined)}
        detail={l => (l.kind === 'region' && open === l.key
          ? <RegionOrders workspace={workspace} onSessionExpired={onSessionExpired} region={l.key} /> : null)}
        empty={{ title: 'No records in this period', detail: 'Missing history is not a confirmed zero' }} />
    </Panel>
  </div>;
}
