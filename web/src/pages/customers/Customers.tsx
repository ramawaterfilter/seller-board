import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { Download, Plus, TriangleAlert } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { send } from '../../costsApi';
import { profitPath, useApiGet, type MoneyValue } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { download, type XlsxCell } from '../../xlsx';
import { MoneyText } from '../../components/atoms/Money';
import { multiple, percent } from '../../utils/format';

/* Customer economics (WP-14): LTV overview (SCR-050), cohorts (SCR-051), repeat customers
   (SCR-052) and replenishment due (SCR-132). Buyers are pseudonyms (market + hashed id);
   no names or contact data exist. Every figure comes from /api/v1/customers; windows older
   than the history are labelled, immature cohort months stay IMMATURE (REQ-171), repeat
   orders are never called subscriptions (REQ-172), and CAC uses all advertising because
   attribution is out of scope (v0.3). */
interface Base { currency: string; from: string; to: string; as_of: string; history_from: string | null;
  history_incomplete: boolean; unknown_buyer_orders: number; flags: string[] }
interface Kpis { customers: number; new_customers: number; sales_per_customer: MoneyValue | null;
  units_per_customer: string | null; orders_per_customer: string | null; profit_per_customer: MoneyValue | null;
  repurchase_rate: string | null; avg_days_between_orders: string | null; cac: MoneyValue | null; roas: string | null;
  poas: string | null }
interface Buyer { buyer: string; market: string; store: string; channel: string; orders: number; units: number;
  sales: MoneyValue | null; profit: MoneyValue | null; first_purchase: string; last_purchase: string; label: string }
interface WindowValue { buyers: number; sales_per_buyer: MoneyValue | null; units_per_buyer: string | null;
  orders_per_buyer: string | null; profit_per_buyer: MoneyValue | null; incomplete_history: boolean }
interface Ltv extends Base { kpis: Kpis; buyers: Buyer[]; buyer_total: number; product_windows: string[];
  products: { key: string; label: string | null; sku: string | null; windows: Record<string, WindowValue> }[] }
interface Cohort { cohort: string; new_buyers: number; acquisition_spend: MoneyValue | null; cac: MoneyValue | null;
  repeat_rate: string | null; median_days_to_second: string | null; payback_month: number | null;
  payback_flag: string | null; cells: (string | MoneyValue | null)[] }
interface Cohorts extends Base { metric: string; cohorts: Cohort[] }
interface Brand { brand: string; buyers: number; repeat_buyers: number; repeat_rate: string | null;
  orders_per_repeat_buyer: string | null; sales: MoneyValue | null; repeat_sales: MoneyValue | null; repeat_share: string | null }
interface Repeat extends Base { brands: Brand[]; subscriptions: { source: string | null; label: string } }
interface Cycle { id: string; variant_id: string; cycle_days: number; grace_days: number; revision: number; sku: string; title: string }
interface Replenishment { as_of: string; horizon: number; cycles: Cycle[];
  products: { variant_id: string; sku: string; title: string; cycle_days: number; grace_days: number; buyers_due: number;
    repurchased: number; repurchase_rate: string | null }[];
  due: { buyer: string; market: string; sku: string; title: string; last_purchase: string; due_date: string;
    status: 'overdue' | 'due'; days: number }[] }
interface Props { workspace: string; preview: boolean; onSessionExpired: () => void }

const WINDOWS: [string, string][] = [['current', 'Current reporting dates'], ['3', 'Trailing 3 months'],
  ['6', 'Trailing 6 months'], ['12', 'Trailing 12 months'], ['24', 'Trailing 24 months'], ['36', 'Trailing 36 months'],
  ['48', 'Trailing 48 months']];
const number = (v: string | null) => (v === null ? '—'
  : new Decimal(v).toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2));
const money = (v: MoneyValue | null): XlsxCell => (v ? { num: v.amount } : null);

function customersPath(endpoint: string, filter: ReturnType<typeof useReportFilter>['filter'], extra: Record<string, string> = {}) {
  return profitPath(endpoint, filter, extra).replace('/profit/', '/customers/');
}

function Preview() {
  return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load customer economics." /></section>;
}

function Notes({ data }: { data: Base }) {
  return <p className="scope-line">{data.from} to {data.to} · {data.currency}
    {data.history_incomplete && <> · <strong>History starts {data.history_from ?? 'later'}</strong>: this window is not fully covered</>}
    {data.unknown_buyer_orders > 0 && <> · {data.unknown_buyer_orders} orders without a buyer identity are left out</>}
    {data.flags.includes('FX_MISSING') && <> · FX rate missing: affected amounts unavailable</>}</p>;
}

function WindowSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <label className="topbar-field"><span>Analysis window</span><select value={value} onChange={e => onChange(e.target.value)}>
    {WINDOWS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>;
}

function Exports({ onExport, disabled }: { onExport: (k: 'csv' | 'xlsx') => void; disabled: boolean }) {
  return <>{(['csv', 'xlsx'] as const).map(k => <button key={k} type="button" className="secondary-button" disabled={disabled}
    onClick={() => onExport(k)}><Download size={15} aria-hidden="true" />{k.toUpperCase()}</button>)}</>;
}

export function LtvOverview({ workspace, preview, onSessionExpired }: Props) {
  const { filter } = useReportFilter();
  const [windowKey, setWindow] = useState('current');
  const [products, setProducts] = useState<'short' | 'long'>('short');
  const body = useApiGet<Ltv>(preview || !workspace ? null : customersPath('ltv', filter, { window: windowKey, products }),
    workspace, onSessionExpired);
  if (preview) return <Preview />;
  const data = body.data;
  const k = data?.kpis;
  const kpis: [string, React.ReactNode][] = k ? [
    ['Customers', k.customers], ['New customers', k.new_customers],
    ['Sales / customer · ex tax', <MoneyText value={k.sales_per_customer} />], ['Units / customer', number(k.units_per_customer)],
    ['Orders / customer', number(k.orders_per_customer)], ['Net profit / customer', <MoneyText value={k.profit_per_customer} />],
    ['Repurchase rate', percent(k.repurchase_rate)], ['Days between orders', number(k.avg_days_between_orders)],
    ['CAC · all advertising', <MoneyText value={k.cac} />], ['ROAS', multiple(k.roas)], ['POAS', multiple(k.poas)],
  ] : [];
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `customers-${data.from}-${data.to}`, 'Customers', [
      ['Buyer', 'Market', 'Store', 'Orders', 'Net units', 'Sales ex tax', 'Net profit', 'First purchase', 'Last purchase', 'Label', 'Currency'],
      ...data.buyers.map(b => [b.buyer, b.market, b.store, b.orders, b.units, money(b.sales), money(b.profit),
        b.first_purchase, b.last_purchase, b.label, data.currency])]);
  }
  return <>
    <section className="panel"><div className="table-toolbar">
      <WindowSelect value={windowKey} onChange={setWindow} />
      <label className="topbar-field"><span>Product window comparison</span>
        <select value={products} onChange={e => setProducts(e.target.value as 'short' | 'long')}>
          <option value="short">3 / 6 / 12 / 24 months</option><option value="long">12 / 24 / 36 / 48 months</option></select></label>
      <Exports onExport={exportAs} disabled={!data?.buyers.length} /></div>
      {data && <Notes data={data} />}</section>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {body.loading && !data && <p role="status" className="loading-panel">Loading customers…</p>}
    {k && <section className="kpi-grid" aria-label="Trailing customer value">
      {kpis.map(([label, value]) => <div className="kpi-card" key={label}><span className="kpi-label">{label}</span>
        <strong>{value}</strong></div>)}</section>}
    {data && <section className="panel data-table" aria-label="Buyers">
      <h2 className="panel-title">Buyers · top {data.buyers.length} of {data.buyer_total} by sales</h2>
      {data.buyers.length ? <div className="table-scroll"><table><caption className="sr-only">Buyers by sales</caption>
        <thead><tr><th scope="col">Buyer / source</th><th scope="col" className="numeric">Orders</th>
          <th scope="col" className="numeric">Net units</th><th scope="col" className="numeric">Sales ex tax</th>
          <th scope="col" className="numeric">Net profit</th><th scope="col">First / last purchase</th></tr></thead>
        <tbody>{data.buyers.map(b => <tr key={b.buyer}>
          <th scope="row">{b.buyer}<span className="tiny muted block">{b.store} · {b.label === 'REPEAT_ORDERS' ? 'Repeat orders' : 'Single order'}</span></th>
          <td className="numeric">{b.orders}</td><td className="numeric">{b.units}</td>
          <td className="numeric"><MoneyText value={b.sales} /></td><td className="numeric"><MoneyText value={b.profit} /></td>
          <td className="tiny">{b.first_purchase}<span className="block">{b.last_purchase}</span></td></tr>)}</tbody></table></div>
        : <EmptyState title="No identified buyers in this window" detail="Orders without a buyer identity are not attributed." />}
    </section>}
    {data && data.products.length > 0 && <section className="panel data-table" aria-label="Product value by trailing window">
      <h2 className="panel-title">Product value by trailing window</h2>
      <div className="table-scroll"><table><caption className="sr-only">Value per buyer of each product, by trailing window</caption>
        <thead><tr><th scope="col">Product</th>{data.product_windows.map(w => <th key={w} scope="col">{w} months</th>)}</tr></thead>
        <tbody>{data.products.map(p => <tr key={p.key}><th scope="row">{p.label ?? 'Unmapped SKU'}
          {p.sku && <span className="tiny muted block">{p.sku}</span>}</th>
          {data.product_windows.map(w => { const v = p.windows[w]; return <td key={w} className="tiny">{v ? <>
            <MoneyText value={v.sales_per_buyer} /> sales / buyer<span className="block">{number(v.units_per_buyer)} units ·
              {' '}{number(v.orders_per_buyer)} orders / buyer</span><span className="block"><MoneyText value={v.profit_per_buyer} /> profit / buyer</span>
            {v.incomplete_history && <span className="block muted">Incomplete history</span>}</> : '—'}</td>; })}</tr>)}
        </tbody></table></div></section>}
  </>;
}

export function Cohorts({ workspace, preview, onSessionExpired }: Props) {
  const { filter } = useReportFilter();
  const [metric, setMetric] = useState('retention');
  const body = useApiGet<Cohorts>(preview || !workspace ? null : customersPath('cohorts', filter, { metric }), workspace, onSessionExpired);
  if (preview) return <Preview />;
  const data = body.data;
  const width = Math.max(0, ...(data?.cohorts ?? []).map(c => c.cells.findIndex(x => x === 'IMMATURE')).filter(i => i >= 0)) + 1;
  const months = Array.from({ length: Math.min(width, 25) }, (_, i) => i);
  const cell = (v: string | MoneyValue | null) => v === 'IMMATURE' ? <span className="tiny muted">Immature</span>
    : v === null ? '—' : typeof v === 'object' ? <MoneyText value={v} /> : percent(v);
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `cohorts-${metric}-${data.as_of}`, 'Cohorts', [
      ['Cohort', 'New buyers', 'Acquisition spend', 'CAC', 'Repeat rate', 'Median days to second purchase', 'Payback month',
        ...months.map(m => `Month ${m}`)],
      ...data.cohorts.map(c => [c.cohort, c.new_buyers, money(c.acquisition_spend), money(c.cac), c.repeat_rate ? { num: c.repeat_rate } : null,
        c.median_days_to_second ? { num: c.median_days_to_second } : null, c.payback_month,
        ...months.map(m => { const v = c.cells[m]; return v === null || v === undefined ? null
          : typeof v === 'object' ? { num: v.amount } : v === 'IMMATURE' ? v : { num: v }; })])]);
  }
  return <section className="panel data-table" aria-label="Cohort maturity and payback">
    <div className="table-toolbar"><h2 className="panel-title">Cohort maturity and payback</h2>
      <label className="topbar-field"><span>Cohort metric</span><select value={metric} onChange={e => setMetric(e.target.value)}>
        <option value="retention">Retention</option><option value="sales">Cumulative sales per buyer</option>
        <option value="contribution">Cumulative contribution before ads</option></select></label>
      <Exports onExport={exportAs} disabled={!data?.cohorts.length} /></div>
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {body.loading && !data && <p role="status" className="loading-panel">Loading cohorts…</p>}
    {data && !data.cohorts.length && <EmptyState title="No buyers yet" detail="Cohorts appear once identified buyers place orders." />}
    {data && data.cohorts.length > 0 && <div className="table-scroll"><table>
      <caption className="sr-only">Acquisition cohorts to {data.as_of}</caption>
      <thead><tr><th scope="col">Cohort</th><th scope="col" className="numeric">New buyers</th><th scope="col" className="numeric">CAC</th>
        <th scope="col" className="numeric">Repeat</th><th scope="col" className="numeric">Median days to 2nd</th>
        <th scope="col" className="numeric">Payback month</th>{months.map(m => <th key={m} scope="col" className="numeric">Month {m}</th>)}</tr></thead>
      <tbody>{data.cohorts.map(c => <tr key={c.cohort}><th scope="row">{c.cohort}</th>
        <td className="numeric">{c.new_buyers}</td><td className="numeric"><MoneyText value={c.cac} /></td>
        <td className="numeric">{percent(c.repeat_rate)}</td><td className="numeric">{number(c.median_days_to_second)}</td>
        <td className="numeric">{c.payback_flag === 'ZERO_CAC' ? '0 · no acquisition cost' : c.payback_month ?? '—'}</td>
        {months.map(m => <td key={m} className="numeric">{cell(c.cells[m] ?? null)}</td>)}</tr>)}</tbody></table></div>}
    <div className="table-footer"><span>Month cells stay immature until the calendar month has ended. CAC = all advertising in the
      cohort month ÷ new buyers (no attribution). Payback counts the acquisition month as month 1, on contribution before ads.</span></div>
  </section>;
}

export function RepeatCustomers({ workspace, preview, onSessionExpired }: Props) {
  const { filter } = useReportFilter();
  const [windowKey, setWindow] = useState('current');
  const body = useApiGet<Repeat>(preview || !workspace ? null : customersPath('repeat', filter, { window: windowKey }),
    workspace, onSessionExpired);
  if (preview) return <Preview />;
  const data = body.data;
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `repeat-customers-${data.from}-${data.to}`, 'Repeat customers', [
      ['Brand', 'Buyers', 'Repeat buyers', 'Repeat rate', 'Orders per repeat buyer', 'Sales ex tax', 'Repeat sales ex tax', 'Repeat share', 'Currency'],
      ...data.brands.map(b => [b.brand, b.buyers, b.repeat_buyers, b.repeat_rate ? { num: b.repeat_rate } : null,
        b.orders_per_repeat_buyer ? { num: b.orders_per_repeat_buyer } : null, money(b.sales), money(b.repeat_sales),
        b.repeat_share ? { num: b.repeat_share } : null, data.currency])]);
  }
  return <section className="panel data-table" aria-label="Repeat customers by brand">
    <div className="table-toolbar"><h2 className="panel-title">Repeat customers by brand</h2>
      <WindowSelect value={windowKey} onChange={setWindow} /><Exports onExport={exportAs} disabled={!data?.brands.length} /></div>
    {data && <Notes data={data} />}
    {body.error && <ErrorState message={body.error} retry={body.retry} />}
    {data && <div className="table-scroll"><table><caption className="sr-only">Repeat customers by brand</caption>
      <thead><tr><th scope="col">Brand</th><th scope="col" className="numeric">Buyers</th><th scope="col" className="numeric">Repeat buyers</th>
        <th scope="col" className="numeric">Repeat rate</th><th scope="col" className="numeric">Orders per repeat buyer</th>
        <th scope="col" className="numeric">Repeat sales ex tax</th><th scope="col" className="numeric">Repeat share of sales</th></tr></thead>
      <tbody>{data.brands.map(b => <tr key={b.brand}><th scope="row">{b.brand}</th><td className="numeric">{b.buyers}</td>
        <td className="numeric">{b.repeat_buyers}</td><td className="numeric">{percent(b.repeat_rate)}</td>
        <td className="numeric">{number(b.orders_per_repeat_buyer)}</td><td className="numeric"><MoneyText value={b.repeat_sales} /></td>
        <td className="numeric">{percent(b.repeat_share)}</td></tr>)}
        {!data.brands.length && <tr><td colSpan={7}><EmptyState title="No identified buyers in this window" detail="Missing history is not a zero." /></td></tr>}
      </tbody></table></div>}
    <div className="table-footer"><span>Repeat buyers placed two or more orders in the window; repeat sales are each buyer's second and
      later orders. These are repeat orders, not subscriptions: no subscription contract source is connected.</span></div>
  </section>;
}

export function ReplenishmentDue({ workspace, csrf, preview, readOnly, onSessionExpired }: Props & { csrf: string; readOnly: boolean }) {
  const { filter } = useReportFilter();
  const [horizon, setHorizon] = useState('30');
  const body = useApiGet<Replenishment>(preview || !workspace ? null : customersPath('replenishment', filter, { horizon }),
    workspace, onSessionExpired);
  const products = useApiGet<{ items: { variant_id: string; sku: string; title: string }[] }>(
    preview || !workspace || readOnly ? null : '/products', workspace, onSessionExpired);
  const [draft, setDraft] = useState({ variant_id: '', cycle_days: '', grace_days: '14' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (preview) return <Preview />;
  const data = body.data;
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); body.retry(); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) body.retry();
    } finally { setBusy(false); }
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await send('POST', '/customers/replenishment-cycles', workspace, csrf,
        { variant_id: draft.variant_id, cycle_days: Number(draft.cycle_days), grace_days: Number(draft.grace_days) });
      setDraft({ variant_id: '', cycle_days: '', grace_days: '14' });
    });
  }
  function exportAs(kind: 'csv' | 'xlsx') {
    if (!data) return;
    download(kind, `replenishment-due-${data.as_of}`, 'Replenishment due', [
      ['Buyer', 'Market', 'SKU', 'Product', 'Last purchase', 'Due date', 'Status', 'Days'],
      ...data.due.map(d => [d.buyer, d.market, d.sku, d.title, d.last_purchase, d.due_date, d.status, d.days])]);
  }
  const used = new Set(data?.cycles.map(c => c.variant_id));
  return <>
    {readOnly && <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
      Read only: this workspace is a demo or your role cannot change cycle settings.</div>}
    {(error || body.error) && <ErrorState message={error || body.error!} retry={body.error ? body.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Add replenishment cycle">
      <h2 className="panel-title">Add replenishment cycle</h2>
      <label className="topbar-field wide-field"><span>Product</span><select required value={draft.variant_id}
        onChange={e => setDraft({ ...draft, variant_id: e.target.value })}><option value="">Choose a product</option>
        {(products.data?.items ?? []).filter(p => !used.has(p.variant_id)).map(p =>
          <option key={p.variant_id} value={p.variant_id}>{p.sku} · {p.title}</option>)}</select></label>
      <label className="topbar-field"><span>Cycle days</span><input required inputMode="numeric" pattern="^\d{1,4}$"
        value={draft.cycle_days} onChange={e => setDraft({ ...draft, cycle_days: e.target.value.trim() })} /></label>
      <label className="topbar-field"><span>Grace days</span><input required inputMode="numeric" pattern="^\d{1,3}$"
        value={draft.grace_days} onChange={e => setDraft({ ...draft, grace_days: e.target.value.trim() })} /></label>
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add</button>
      <p className="tiny muted">Next purchase falls due at last purchase + cycle days; a purchase within cycle + grace counts as a repurchase.</p>
    </form>}
    {data && <section className="panel data-table" aria-label="Replenishment cycles">
      <h2 className="panel-title">Cycles and repurchase</h2>
      <div className="table-scroll"><table><caption className="sr-only">Replenishment cycles and repurchase rates</caption>
        <thead><tr><th scope="col">Product</th><th scope="col" className="numeric">Cycle</th><th scope="col" className="numeric">Grace</th>
          <th scope="col" className="numeric">Purchases fallen due</th><th scope="col" className="numeric">Repurchased in time</th>
          <th scope="col" className="numeric">Repurchase rate</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{data.products.map(p => { const c = data.cycles.find(x => x.variant_id === p.variant_id)!; return <tr key={p.variant_id}>
          <th scope="row">{p.title}<span className="tiny muted block">{p.sku}</span></th><td className="numeric">{p.cycle_days} days</td>
          <td className="numeric">{p.grace_days} days</td><td className="numeric">{p.buyers_due}</td><td className="numeric">{p.repurchased}</td>
          <td className="numeric">{percent(p.repurchase_rate)}</td>
          <td>{!readOnly && <button type="button" className="secondary-button" disabled={busy} aria-label={`Remove cycle for ${p.sku}`}
            onClick={() => void run(() => send('DELETE', `/customers/replenishment-cycles/${c.id}?revision=${c.revision}`, workspace, csrf))}>
            Remove</button>}</td></tr>; })}
          {!data.products.length && <tr><td colSpan={7}><EmptyState title="No cycles configured"
            detail="Add a cycle for consumables such as cartridges or candles to see who is due." /></td></tr>}</tbody></table></div>
    </section>}
    {data && data.products.length > 0 && <section className="panel data-table" aria-label="Replenishment due list">
      <div className="table-toolbar"><h2 className="panel-title">Due list</h2>
        <label className="topbar-field"><span>Due within</span><select value={horizon} onChange={e => setHorizon(e.target.value)}>
          {['7', '14', '30', '60', '90'].map(d => <option key={d} value={d}>{d} days</option>)}</select></label>
        <Exports onExport={exportAs} disabled={!data.due.length} /></div>
      <div className="table-scroll"><table><caption className="sr-only">Buyers due for replenishment as of {data.as_of}</caption>
        <thead><tr><th scope="col">Buyer</th><th scope="col">Product</th><th scope="col">Last purchase</th><th scope="col">Due</th>
          <th scope="col">Status</th></tr></thead>
        <tbody>{data.due.slice(0, 500).map(d => <tr key={`${d.buyer}-${d.sku}`}><th scope="row">{d.buyer}</th>
          <td className="tiny">{d.sku}</td><td>{d.last_purchase}</td><td>{d.due_date}</td>
          <td>{d.status === 'overdue' ? `Overdue ${-d.days} days` : d.days === 0 ? 'Due today' : `Due in ${d.days} days`}</td></tr>)}
          {!data.due.length && <tr><td colSpan={5}><EmptyState title="Nobody is due" detail="No buyer reaches a cycle within this horizon." /></td></tr>}
        </tbody></table></div>
      {data.due.length > 500 && <p className="tiny muted">Showing 500 of {data.due.length}; exports include all.</p>}
    </section>}
  </>;
}
