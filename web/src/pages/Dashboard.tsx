import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, ChevronDown, CircleHelp, Database, Search, TriangleAlert, X } from 'lucide-react';
import { EmptyState } from '../components/ui';
import { PERIODS, useReportFilter } from '../shell/filters';

// Tile set follows the mockup: Today, Yesterday, MTD, forecast, last month (SCR-010/SCR-120).
const tiles = ['Today', 'Yesterday', 'Month to date', 'This month · forecast', 'Last month'];
const metrics = ['Sales incl. tax', 'Orders', 'Net units', 'Returned quantity', 'Advertising cost', 'Gross profit', 'Net profit'];
const kpis: [string, string][] = [
  ['Sales incl. tax', 'Selected dates'], ['Net profit', 'After recorded costs'],
  ['NP margin · ex. tax', 'Profit / ex-tax sales'], ['Orders', 'Net units'],
  ['Blended ROAS', 'Sales incl. tax / advertising'], ['POAS', 'Net profit / advertising'],
  ['MER', 'D2C only · B2B excluded'],
];

export function Dashboard() {
  const { filter } = useReportFilter();
  const [tableView, setTableView] = useState('Products');
  const [search, setSearch] = useState('');
  const [lineage, setLineage] = useState('');
  const dialog = useRef<HTMLDialogElement>(null);
  const tileRow = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (lineage) dialog.current?.showModal();
  }, [lineage]);
  function closeDrawer() { dialog.current?.close(); setLineage(''); }
  const period = PERIODS.find(([key]) => key === filter.period)?.[1] ?? filter.period;
  const scope = `${filter.channel || 'All channels'} · ${period}`;

  return <>
    <section className="kpi-grid" aria-label="Key figures">{kpis.map(([label, hint]) =>
      <button type="button" className="kpi-card" key={label} onClick={() => setLineage(`${label} · ${scope}`)}>
        <span className="kpi-label">{label}</span>
        <strong aria-label={`${label}: data unavailable`}>—</strong>
        <span className="tiny muted">{hint}</span></button>)}</section>
    <div className="tile-navigation"><span>Period tiles</span><div className="inline-actions"><button className="icon-button" aria-label="Scroll to previous period" onClick={() => tileRow.current?.scrollBy({ left: -272 })}><ArrowLeft size={17} /></button><button className="icon-button" aria-label="Scroll to next period" onClick={() => tileRow.current?.scrollBy({ left: 272 })}><ArrowRight size={17} /></button></div></div>
    <div className="tile-grid" ref={tileRow}>{tiles.map(p => <section className="period-tile" key={p} aria-label={`${p} profit metrics`}><div className="tile-heading"><h2>{p}</h2><span className="metric-flag">{p.includes('forecast') ? 'Estimate' : 'Missing'}</span></div>
      <div className="tile-metrics">{metrics.map(metric => <div className={`metric ${metric === 'Net profit' ? 'net-profit' : ''}`} key={metric}><span>{metric}</span><strong aria-label={`${metric}: data unavailable`}>—</strong></div>)}</div>
      <button className="tile-more" onClick={() => setLineage(`${p} · ${filter.channel || 'All channels'}`)}>More · P&amp;L<ChevronDown size={16} /></button></section>)}</div>
    <section className="panel data-table"><div className="table-toolbar"><h2 className="panel-title">Product performance</h2><div className="table-tabs" role="group" aria-label="Record type">{['Products', 'Order Items'].map(t => <button key={t} aria-pressed={tableView === t} onClick={() => setTableView(t)}>{t}</button>)}</div><label className="search-field"><Search size={17} /><span className="sr-only">Search {tableView.toLowerCase()}</span><input placeholder="Product or SKU" value={search} onChange={e => setSearch(e.target.value)} /></label></div>
      <div className="table-scroll"><table><caption className="sr-only">{tableView} for {scope}</caption><thead><tr>{[tableView === 'Products' ? 'Product / group' : 'Order item', 'Net units', 'Returned quantity', 'Sales incl. tax', 'Advertising cost', 'Gross profit', 'Net profit', 'Gross margin · ex. tax', 'ROI'].map((col, index) => <th key={col} scope="col" className={index > 0 ? 'numeric' : ''}>{col}</th>)}</tr></thead><tbody><tr><td colSpan={9}><EmptyState title={search ? 'No searchable records yet' : `No ${tableView.toLowerCase()} to display`} detail="Channel ingestion and the reporting API are still being built. Financial values will remain missing until source data is available." /></td></tr></tbody></table></div>
      <div className="table-footer"><span>No source records loaded</span><span>{scope}</span></div></section>
    <div className="info-note"><CircleHelp size={17} /><span>Amounts, margins and channel totals will come from the API. This interface performs no financial calculations.</span></div>
    <dialog ref={dialog} className="lineage-dialog" onClose={() => setLineage('')} onClick={e => { if (e.target === e.currentTarget) closeDrawer(); }} aria-labelledby="lineage-title"><div className="drawer-header"><span className="eyebrow">PROVENANCE & COMPLETENESS</span><button className="icon-button" onClick={closeDrawer} aria-label="Close details"><X size={21} /></button></div><h2 id="lineage-title">{lineage}</h2><p className="muted">Understand the source behind each number.</p><div className="drawer-status"><TriangleAlert size={19} /><strong>Missing · No reporting API</strong></div><dl><dt>Sources</dt><dd>Not connected</dd><dt>Last sync</dt><dd>Unavailable</dd><dt>Calculation status</dt><dd>Not computed</dd><dt>Reporting currency & timezone</dt><dd>Pending workspace configuration</dd></dl><div className="info-note"><Database size={19} /><span>Source records, calculation versions and reconciliation flags will appear here when ingestion and reporting are implemented.</span></div><button className="secondary-button" onClick={closeDrawer}>Close details</button></dialog>
  </>;
}
