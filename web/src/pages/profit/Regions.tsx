import { Fragment, useMemo, useState } from 'react';
import Decimal from 'decimal.js';
import { Download } from 'lucide-react';
import { EmptyState, ErrorState } from '../../components/ui';
import { When } from '../../components/ui/When';
import { profitPath, useApiGet, type Metrics, type OrderItems, type Regions as RegionsBody } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { download, type XlsxCell } from '../../xlsx';
import { MoneyText } from '../../components/atoms/Money';
import { GEOS, geoOf, regionName } from './geo';

/* Regional performance (SCR-014, CALC-111): ship-to regions as supplied by the source
   (Shopify shipping address; B2B place of supply). Missing geography stays "Unknown" and is
   never inferred from the store, currency or entity. Store-level costs are allocated to a
   store's regions by sales share so regions add up to the P&L. Tiles are an equal-area
   cartogram, not boundaries. */
type MapMetric = 'sales' | 'net_profit';
const DETAIL_LABELS = { region: 'State / region', country: 'Country only', unknown: 'No destination supplied' };

function tileClass(value: Metrics['sales'], max: Decimal): string {
  if (value === null) return 'geo-tile heat-null';
  const v = new Decimal(value.amount);
  if (v.isZero() || max.isZero()) return 'geo-tile heat-0';
  const level = Math.min(4, Math.ceil(v.abs().dividedBy(max).times(4).toNumber()));
  return `geo-tile ${v.isNegative() ? 'heat-neg' : 'heat'}-${level}`;
}

function RegionOrders({ workspace, onSessionExpired, region }: { workspace: string; onSessionExpired: () => void; region: string }) {
  const { filter } = useReportFilter();
  const orders = useApiGet<OrderItems>(profitPath('order-items', filter, { region, limit: '20' }), workspace, onSessionExpired);
  if (orders.error) return <ErrorState message={orders.error} retry={orders.retry} />;
  if (!orders.data) return <p role="status" className="tiny">Loading orders…</p>;
  return <div className="table-scroll"><table>
    <caption className="sr-only">Orders shipped to {regionName(region)}</caption>
    <thead><tr><th scope="col">Order</th><th scope="col">Placed</th><th scope="col" className="numeric">Sales incl. tax</th>
      <th scope="col" className="numeric">Net profit</th></tr></thead>
    <tbody>{orders.data.items.map(o => <tr key={o.order_id}><th scope="row">{o.order_ref}</th>
      <td>{o.timezone ? <When value={o.placed_at} tz={o.timezone} /> : '—'}</td>
      <td className="numeric"><MoneyText value={o.metrics.sales} /></td>
      <td className="numeric"><MoneyText value={o.metrics.net_profit} /></td></tr>)}</tbody></table>
    <p className="tiny muted">{orders.data.total > 20 ? `Latest 20 of ${orders.data.total} orders.` : `${orders.data.total} orders.`}
      {' '}Order items lists every order with search and paging.</p></div>;
}

export function Regions({ workspace, preview, onSessionExpired }: { workspace: string; preview: boolean; onSessionExpired: () => void }) {
  const { filter } = useReportFilter();
  const body = useApiGet<RegionsBody>(preview || !workspace ? null : profitPath('regions', filter), workspace, onSessionExpired);
  const [metric, setMetric] = useState<MapMetric>('sales');
  const [geo, setGeo] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const items = body.data?.items ?? [];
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

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load regional figures." /></section>;
  function exportAs(kind: 'csv' | 'xlsx') {
    const money = (v: Metrics['sales']): XlsxCell => (v ? { num: v.amount } : null);
    const rows: XlsxCell[][] = [['Region', 'Key', 'Geography detail', 'Orders', 'Net units', 'Sales incl. tax', 'Net profit', 'Currency'],
      ...items.map(r => [regionName(r.key), r.key, DETAIL_LABELS[r.detail], r.orders, r.metrics.units, money(r.metrics.sales),
        money(r.metrics.net_profit), body.data?.currency ?? '']),
      ...(body.data?.unallocated ? [['Unallocated (account level)', '', '', 0, 0, money(body.data.unallocated.sales),
        money(body.data.unallocated.net_profit), body.data.currency]] : [])];
    download(kind, `regions-${body.data?.from}-${body.data?.to}`, 'Regions', rows);
  }
  const tiles = shown ? Object.entries(GEOS[shown].tiles) : [];
  const cols = Math.max(1, ...tiles.map(([, [c]]) => c + 1));
  return <>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    <section className="panel" aria-label="Regional map">
      <div className="table-toolbar"><h2 className="panel-title">Regional map</h2>
        {geos.length > 1 && <label className="topbar-field"><span>Map</span><select value={shown} onChange={e => setGeo(e.target.value)}>
          {geos.map(g => <option key={g} value={g}>{GEOS[g].label}</option>)}</select></label>}
        <div className="table-tabs" role="group" aria-label="Map metric">
          <button type="button" aria-pressed={metric === 'sales'} onClick={() => setMetric('sales')}>Sales incl. tax</button>
          <button type="button" aria-pressed={metric === 'net_profit'} onClick={() => setMetric('net_profit')}>Net profit</button></div>
        <button type="button" className="secondary-button" onClick={() => exportAs('csv')} disabled={!items.length}>
          <Download size={15} aria-hidden="true" />CSV</button>
        <button type="button" className="secondary-button" onClick={() => exportAs('xlsx')} disabled={!items.length}>
          <Download size={15} aria-hidden="true" />XLSX</button></div>
      {body.loading && !body.data && <p role="status" className="loading-panel">Loading regions…</p>}
      {body.data && !items.length && <EmptyState title="No records in this period" detail="Missing history is not a confirmed zero." />}
      {shown && <div className="geo-grid" style={{ gridTemplateColumns: `repeat(${cols}, 3rem)` }}>
        {tiles.map(([key, [c, r, name]]) => {
          const row = byKey.get(key);
          const value = row?.metrics[metric];
          return <button key={key} type="button" style={{ gridColumn: c + 1, gridRow: r + 1 }}
            className={row ? tileClass(value ?? null, max) : 'geo-tile geo-empty'} disabled={!row}
            aria-pressed={open === key} onClick={() => setOpen(open === key ? null : key)}
            aria-label={`${name}: ${row ? (value ? `${value.amount} ${value.currency}` : 'amount unavailable') : 'no matching records'}`}>
            {key.split('-').pop()}</button>;
        })}</div>}
      <p className="tiny muted">Colour intensity follows the absolute value; coral is negative, hatched is unavailable, outlined
        tiles have no matching records. Tiles are equal-sized positions, not borders. Select a tile for its orders.</p>
    </section>
    <section className="panel data-table" aria-label="All regional totals">
      <div className="table-scroll"><table>
        <caption className="sr-only">Regional totals {body.data?.from} to {body.data?.to}</caption>
        <thead><tr><th scope="col">Region</th><th scope="col">Geography detail</th><th scope="col" className="numeric">Orders</th>
          <th scope="col" className="numeric">Net units</th><th scope="col" className="numeric">Sales incl. tax</th>
          <th scope="col" className="numeric">Net profit</th><th scope="col"><span className="sr-only">Orders</span></th></tr></thead>
        <tbody>{items.map(r => <Fragment key={r.key}>
          <tr><th scope="row">{regionName(r.key)}<span className="tiny muted block">{r.key}</span></th>
            <td className="tiny">{DETAIL_LABELS[r.detail]}{!geoOf(r.key) && ' · not on a map'}</td>
            <td className="numeric">{r.orders}</td><td className="numeric">{r.metrics.units}</td>
            <td className="numeric"><MoneyText value={r.metrics.sales} /></td>
            <td className="numeric"><MoneyText value={r.metrics.net_profit} /></td>
            <td><button type="button" className="secondary-button" aria-expanded={open === r.key}
              aria-label={`View orders for ${regionName(r.key)}`}
              onClick={() => setOpen(open === r.key ? null : r.key)}>View orders</button></td></tr>
          {open === r.key && <tr><td colSpan={7}>
            <RegionOrders workspace={workspace} onSessionExpired={onSessionExpired} region={r.key} /></td></tr>}
        </Fragment>)}
          {body.data?.unallocated && <tr><th scope="row">Unallocated (account level)</th><td className="tiny">Costs of stores without sales</td>
            <td /><td /><td className="numeric"><MoneyText value={body.data.unallocated.sales} /></td>
            <td className="numeric"><MoneyText value={body.data.unallocated.net_profit} /></td><td /></tr>}
          {body.data && <tr className="total-row"><th scope="row">All regions</th><td /><td className="numeric">{body.data.totals.orders}</td>
            <td className="numeric">{body.data.totals.units}</td><td className="numeric"><MoneyText value={body.data.totals.sales} /></td>
            <td className="numeric"><MoneyText value={body.data.totals.net_profit} /></td><td /></tr>}
        </tbody></table></div>
      {outside.length > 0 && <p className="tiny muted">{outside.length} row{outside.length === 1 ? '' : 's'} (country-only, unknown or
        unmapped) stay in this table and every export; no location is invented.</p>}
    </section>
  </>;
}
