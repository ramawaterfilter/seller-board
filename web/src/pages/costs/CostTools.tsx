import { useState, type FormEvent } from 'react';
import { Download, Plus, Upload } from 'lucide-react';
import { EmptyState, ErrorState, StatusBadge } from '../../components/ui';
import { When } from '../../components/ui/When';
import { send } from '../../costsApi';
import { profitPath, useApiGet, type MoneyValue } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { MoneyText, percent } from '../profit/format';
import { downloadFile, useRunner } from '../reports/Reports';

/* Products & COGS completion (replica M11a): landed-cost elements (SCR-022, CALC-008), bundles
   (SCR-024), cost import / export and recurring feeds (SCR-023 / SCR-025, CALC-087) and the refunds
   report (SCR-034, CALC-009 / CALC-082). The API does every calculation; amounts are typed as text
   and sent as decimal strings. */
interface Props { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }
const ELEMENTS: [string, string][] = [['purchase', 'Purchase'], ['freight', 'Freight'], ['duty', 'Duty'], ['insurance', 'Insurance'],
  ['inbound', 'Inbound handling'], ['other', 'Other']];
const SIGNED = '^-?\\d{1,14}(\\.\\d{1,4})?$';

function Preview() {
  return <section className="panel"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to manage product costs." /></section>;
}

interface Batch { id: string; sku: string; title: string; receipt_date: string; unit_cost: MoneyValue; currency: string; units_received: string | null;
  landed: boolean; duty_policy: string; cost_status: string; revision: number; source: string;
  elements: { element: string; amount: MoneyValue; currency: string; element_date: string; final: boolean; note: string | null }[] }

export function LandedCost(p: Props) {
  const list = useApiGet<{ items: Batch[] }>(p.preview || !p.workspace ? null : '/landed-cost', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, list.retry);
  const [open, setOpen] = useState<string>('');
  const [draft, setDraft] = useState<{ units: string; duty: string; rows: Record<string, string>; day: string; final: boolean }>(
    { units: '', duty: 'in_cogs', rows: {}, day: '', final: false });
  if (p.preview) return <Preview />;
  function edit(b: Batch) {
    setOpen(b.id);
    const rows: Record<string, string> = {};
    for (const e of b.elements) rows[e.element] = e.amount.amount;
    setDraft({ units: b.units_received ?? '', duty: b.duty_policy, rows, day: b.elements[0]?.element_date ?? b.receipt_date,
      final: b.elements.length > 0 && b.elements.every(e => e.final) });
  }
  function save(b: Batch, e: FormEvent) {
    e.preventDefault();
    const elements = ELEMENTS.filter(([k]) => draft.rows[k]).map(([k]) => ({ element: k, amount: draft.rows[k], currency: b.currency,
      element_date: draft.day, final: draft.final }));
    void run(() => send('PUT', `/cost-batches/${b.id}/elements`, p.workspace, p.csrf, { revision: b.revision, units_received: draft.units,
      duty_policy: draft.duty, elements })).then(ok => { if (ok) setOpen(''); });
  }
  const items = list.data?.items ?? [];
  return <>
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    <section className="panel data-table" aria-label="Landed cost">
      <div className="table-toolbar"><h2 className="panel-title">Landed cost per batch</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Cost batches with landed-cost elements</caption>
        <thead><tr><th scope="col">Batch</th><th scope="col">Received</th><th scope="col" className="numeric">Units</th>
          {ELEMENTS.slice(0, 4).map(([, l]) => <th key={l} scope="col" className="numeric">{l}</th>)}
          <th scope="col" className="numeric">Unit cost</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{items.map(b => [
          <tr key={b.id}><th scope="row">{b.sku}<span className="tiny muted block">{b.title}</span></th><td>{b.receipt_date}</td>
            <td className="numeric">{b.units_received ?? '—'}</td>
            {ELEMENTS.slice(0, 4).map(([k]) => { const el = b.elements.find(e => e.element === k);
              return <td key={k} className="numeric">{el ? <MoneyText value={el.amount} /> : '—'}</td>; })}
            <td className="numeric"><MoneyText value={b.unit_cost} /></td>
            <td>{b.landed ? <StatusBadge tone={b.cost_status === 'actual' ? 'success' : 'warning'} label={b.cost_status === 'actual' ? 'Final' : 'Estimate'} />
              : <span className="tiny muted">Unit cost entered</span>}</td>
            <td>{!p.readOnly && <button type="button" className="secondary-button" aria-label={`Edit elements of ${b.sku} ${b.receipt_date}`}
              onClick={() => edit(b)}>Edit elements</button>}</td></tr>,
          open === b.id && <tr key={`${b.id}-edit`}><td colSpan={10}>
            <form className="batch-form" aria-label={`Landed-cost elements for ${b.sku}`} onSubmit={e => save(b, e)}>
              <label className="topbar-field"><span>Units received</span><input required inputMode="decimal" pattern="^\d{1,10}(\.\d{1,4})?$"
                value={draft.units} onChange={e => setDraft({ ...draft, units: e.target.value.trim() })} /></label>
              {ELEMENTS.map(([k, l]) => <label key={k} className="topbar-field"><span>{l} ({b.currency})</span><input inputMode="decimal" pattern={SIGNED}
                value={draft.rows[k] ?? ''} onChange={e => setDraft({ ...draft, rows: { ...draft.rows, [k]: e.target.value.trim() } })} /></label>)}
              <label className="topbar-field"><span>Element date</span><input type="date" required value={draft.day} onChange={e => setDraft({ ...draft, day: e.target.value })} /></label>
              <label className="topbar-field"><span>Duty</span><select value={draft.duty} onChange={e => setDraft({ ...draft, duty: e.target.value })}>
                <option value="in_cogs">In COGS</option><option value="expense">Booked as an expense</option></select></label>
              <label className="tiny inline-check"><input type="checkbox" checked={draft.final} onChange={e => setDraft({ ...draft, final: e.target.checked })} /> All amounts final</label>
              <button type="submit" className="primary-button" disabled={busy}>Save elements</button>
              <button type="button" className="secondary-button" onClick={() => setOpen('')}>Cancel</button>
              <p className="tiny muted">Unit cost = (purchase + freight + duty + insurance + inbound + other) ÷ units. A negative amount is a supplier credit.
                Duty booked as an expense is left out here so it is never counted twice. Until every amount is final the cost shows as an estimate.</p>
            </form></td></tr>,
        ])}
          {!list.loading && !items.length && <tr><td colSpan={10}><EmptyState title="No cost batches" detail="Add a batch under COGS batches first." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}

interface BundleRow { variant_id: string; sku: string; title: string; unit_cost: MoneyValue | null;
  components: { variant_id: string; sku: string; title: string; units: string; unit_cost: MoneyValue | null }[] }
interface ProductOption { variant_id: string; sku: string; title: string }

export function Bundles(p: Props) {
  const list = useApiGet<{ items: BundleRow[] }>(p.preview || !p.workspace ? null : '/bundles', p.workspace, p.onSessionExpired);
  const products = useApiGet<{ items: ProductOption[] }>(p.preview || !p.workspace ? null : '/products', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, list.retry);
  const [bundle, setBundle] = useState('');
  const [parts, setParts] = useState<{ variant_id: string; units: string }[]>([{ variant_id: '', units: '1' }]);
  if (p.preview) return <Preview />;
  const options = products.data?.items ?? [];
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('PUT', `/bundles/${bundle}`, p.workspace, p.csrf, { components: parts.filter(x => x.variant_id) }))
      .then(ok => { if (ok) { setBundle(''); setParts([{ variant_id: '', units: '1' }]); } });
  }
  return <>
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    <section className="panel data-table" aria-label="Bundles">
      <div className="table-toolbar"><h2 className="panel-title">Bundles and components</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Bundles</caption>
        <thead><tr><th scope="col">Bundle</th><th scope="col">Component</th><th scope="col" className="numeric">Units per bundle</th>
          <th scope="col" className="numeric">Component cost today</th><th scope="col" className="numeric">Bundle cost today</th></tr></thead>
        <tbody>{(list.data?.items ?? []).flatMap(b => b.components.map((c, i) => <tr key={`${b.variant_id}-${c.variant_id}`}>
          {i === 0 ? <th scope="row" rowSpan={b.components.length}>{b.sku}<span className="tiny muted block">{b.title}</span></th> : null}
          <td>{c.sku}<span className="tiny muted block">{c.title}</span></td><td className="numeric">{c.units}</td>
          <td className="numeric"><MoneyText value={c.unit_cost} /></td>
          {i === 0 ? <td className="numeric" rowSpan={b.components.length}><MoneyText value={b.unit_cost} /></td> : null}</tr>))}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={5}><EmptyState title="No bundles" detail="Map a kit or multipack to its single products." /></td></tr>}
        </tbody></table></div>
      <div className="table-footer"><span>A bundle's cost is the sum of its components on each date their costs change; if any component has no cost, the bundle's COGS stays unknown.</span></div>
    </section>
    {!p.readOnly && <form className="panel batch-form" aria-label="Map bundle" onSubmit={submit}>
      <h2 className="panel-title">Map a bundle</h2>
      <label className="topbar-field wide-field"><span>Bundle product</span><select required value={bundle} onChange={e => setBundle(e.target.value)}>
        <option value="">Choose…</option>{options.map(o => <option key={o.variant_id} value={o.variant_id}>{o.sku} · {o.title}</option>)}</select></label>
      {parts.map((x, i) => <div key={i} className="inline-actions">
        <label className="topbar-field wide-field"><span>Component {i + 1}</span><select value={x.variant_id}
          onChange={e => setParts(parts.map((y, j) => (j === i ? { ...y, variant_id: e.target.value } : y)))}>
          <option value="">Choose…</option>{options.filter(o => o.variant_id !== bundle).map(o => <option key={o.variant_id} value={o.variant_id}>{o.sku} · {o.title}</option>)}</select></label>
        <label className="topbar-field"><span>Units</span><input inputMode="decimal" pattern="^\d{1,10}(\.\d{1,4})?$" value={x.units}
          onChange={e => setParts(parts.map((y, j) => (j === i ? { ...y, units: e.target.value.trim() } : y)))} /></label></div>)}
      <button type="button" className="secondary-button" onClick={() => setParts([...parts, { variant_id: '', units: '1' }])}><Plus size={16} aria-hidden="true" />Add component</button>
      <button type="submit" className="primary-button" disabled={busy || !bundle}>Save bundle</button>
      <p className="tiny muted">Saving replaces the bundle's components. Leave every component empty to unmap it.</p>
    </form>}
  </>;
}

interface ImportResult { rows: number; valid_rows: number; errors: { row: number; field: string; message: string }[]; batches?: number; already_applied?: boolean }
interface Feed { id: string; name: string; url: string; active: boolean; last_run_at: string | null; last_status: string | null; last_rows: number | null; revision: number }

export function CostImport(p: Props) {
  const history = useApiGet<{ items: { id: string; source: string; file_name: string; row_count: number; batches: number; created_at: string }[] }>(
    p.preview || !p.workspace ? null : '/cost-import', p.workspace, p.onSessionExpired);
  const feeds = useApiGet<{ items: Feed[] }>(p.preview || !p.workspace ? null : '/cogs-feeds', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { history.retry(); feeds.retry(); });
  const [file, setFile] = useState({ name: 'product-costs.csv', content: '' });
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  const [feed, setFeed] = useState({ name: '', url: '' });
  if (p.preview) return <Preview />;
  const go = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', '/cost-import', p.workspace, p.csrf, { mode, file_name: file.name, content: file.content });
    setResult(r); setValidated(mode === 'validate_only' && !r.errors.length ? file.content : '');
  });
  return <>
    {(error || history.error) && <ErrorState message={error || history.error!} />}
    <section className="panel batch-form" aria-label="Import product costs">
      <h2 className="panel-title">Import product costs (CSV)</h2>
      <button type="button" className="secondary-button" disabled={busy} onClick={() => void run(() => downloadFile('/cost-export', p.workspace, 'product-costs.csv'))}>
        <Download size={16} aria-hidden="true" />Export current costs</button>
      <label className="topbar-field wide-field"><span>CSV file</span><input type="file" accept=".csv,text/csv" disabled={p.readOnly}
        onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ name: f.name, content }); setResult(null); }); }} /></label>
      <label className="topbar-field wide-field"><span>CSV content</span><textarea rows={5} disabled={p.readOnly} value={file.content}
        placeholder="sku,receipt_date,unit_cost,currency,comment" onChange={e => { setFile({ ...file, content: e.target.value }); setResult(null); }} /></label>
      <button type="button" className="secondary-button" disabled={busy || p.readOnly || !file.content} onClick={() => go('validate_only')}>Validate rows</button>
      <button type="button" className="primary-button" disabled={busy || p.readOnly || !validated || validated !== file.content} onClick={() => go('commit')}>
        <Upload size={16} aria-hidden="true" />Apply costs</button>
      <p className="tiny muted">Rows match a product by its SKU or Shopify variant id. Validation writes nothing; applying adds one cost batch per row,
        and the same file is never applied twice. Cells starting with = + or @ are refused.</p>
    </section>
    {result && <section className="panel data-table" role="status" aria-label="Import result">
      <div className="table-toolbar"><h2 className="panel-title">{result.already_applied ? 'This file was applied earlier' :
        `${result.valid_rows} valid rows · ${result.errors.length} problems${result.batches != null ? ` · ${result.batches} batches added` : ''}`}</h2></div>
      {result.errors.length > 0 && <div className="table-scroll"><table><caption className="sr-only">Problems</caption>
        <thead><tr><th scope="col">Row</th><th scope="col">Field</th><th scope="col">Problem</th></tr></thead>
        <tbody>{result.errors.map((e, i) => <tr key={i}><th scope="row">{e.row}</th><td>{e.field}</td><td>{e.message}</td></tr>)}</tbody></table></div>}
    </section>}
    <section className="panel data-table" aria-label="Recurring cost feeds">
      <div className="table-toolbar"><h2 className="panel-title">Recurring cost feeds</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Cost feeds</caption>
        <thead><tr><th scope="col">Feed</th><th scope="col">Last run</th><th scope="col">Result</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(feeds.data?.items ?? []).map(f => <tr key={f.id}><th scope="row">{f.name}<span className="tiny muted block">{f.url}</span></th>
          <td className="tiny"><When value={f.last_run_at} tz="Asia/Kolkata" /></td>
          <td>{f.last_status === 'ok' ? <StatusBadge tone="success" label={`${f.last_rows ?? 0} batches`} /> : f.last_status ? <StatusBadge tone="danger" label={f.last_status.replaceAll('_', ' ').toLowerCase()} /> : '—'}</td>
          <td>{!p.readOnly && <span className="inline-actions">
            <button type="button" className="secondary-button" disabled={busy || !f.active} aria-label={`Run ${f.name} now`}
              onClick={() => void run(() => send('POST', `/cogs-feeds/${f.id}/run`, p.workspace, p.csrf))}>Run now</button>
            <button type="button" className="secondary-button" disabled={busy} aria-label={`${f.active ? 'Pause' : 'Resume'} ${f.name}`}
              onClick={() => void run(() => send('PATCH', `/cogs-feeds/${f.id}`, p.workspace, p.csrf, { revision: f.revision, active: !f.active }))}>
              {f.active ? 'Pause' : 'Resume'}</button></span>}</td></tr>)}
          {!feeds.data?.items.length && <tr><td colSpan={4}><EmptyState title="No feeds" detail="Point to a published CSV (for example a Google Sheet published as CSV)." /></td></tr>}
        </tbody></table></div>
      {!p.readOnly && <form className="batch-form" aria-label="Add feed" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/cogs-feeds', p.workspace, p.csrf, feed)).then(ok => { if (ok) setFeed({ name: '', url: '' }); }); }}>
        <label className="topbar-field"><span>Feed name</span><input required maxLength={80} value={feed.name} onChange={e => setFeed({ ...feed, name: e.target.value })} /></label>
        <label className="topbar-field wide-field"><span>Published CSV address (https)</span><input required type="url" pattern="^https://.+" maxLength={500}
          value={feed.url} onChange={e => setFeed({ ...feed, url: e.target.value.trim() })} /></label>
        <button type="submit" className="secondary-button" disabled={busy}>Add feed</button>
        <p className="tiny muted">Feeds use the same columns and checks as the import. Only public https addresses are allowed; redirects and internal
          addresses are refused. Runs start here until the background scheduler exists.</p>
      </form>}
    </section>
    <section className="panel data-table" aria-label="Import history">
      <div className="table-toolbar"><h2 className="panel-title">Applied files</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Applied cost files</caption>
        <thead><tr><th scope="col">File</th><th scope="col">Source</th><th scope="col" className="numeric">Batches</th><th scope="col">Applied</th></tr></thead>
        <tbody>{(history.data?.items ?? []).map(h => <tr key={h.id}><th scope="row">{h.file_name}</th><td>{h.source === 'feed' ? 'Feed' : 'Upload'}</td>
          <td className="numeric">{h.batches}</td><td className="tiny"><When value={h.created_at} tz="Asia/Kolkata" /></td></tr>)}
          {!history.data?.items.length && <tr><td colSpan={4}><EmptyState title="Nothing applied yet" detail="Applied files appear here." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}

interface RefundItem { id: string; day: string; store: string; order: string | null; sku: string | null; qty: number; condition: string;
  reason: string | null; principal: MoneyValue; shipping: MoneyValue; tax: MoneyValue; unit_cost: MoneyValue | null;
  cogs_restored: MoneyValue | null; unsellable_loss: MoneyValue | null }
interface StoreSetting { id: string; name: string; channel: string; refund_booking: string; refunded_cogs_policy: string; revision: number }
const CONDITION: Record<string, string> = { SELLABLE: 'Restocked', UNSELLABLE: 'Unsellable', PENDING: 'Pending (counted unsellable)', UNKNOWN: 'Unknown (counted unsellable)' };

export function RefundsReport(p: Props) {
  const { filter } = useReportFilter();
  const data = useApiGet<{ items: RefundItem[]; units: { returned: number; sold: number; sellable: number; pct_refunds: string | null; sellable_pct: string | null };
    totals: { currency: string; refunded: MoneyValue; cogs_restored: MoneyValue | null; unsellable_loss: MoneyValue | null }[] }>(
    p.preview || !p.workspace ? null : profitPath('refunds-report', filter), p.workspace, p.onSessionExpired);
  const stores = useApiGet<{ stores: StoreSetting[] }>(p.preview || !p.workspace ? null : '/stores', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { data.retry(); stores.retry(); });
  if (p.preview) return <Preview />;
  const d = data.data;
  return <>
    {(error || data.error) && <ErrorState message={error || data.error!} />}
    {d && <section className="kpi-grid" aria-label="Refund rates">
      <div className="kpi-card"><span className="kpi-label">% refunds (units)</span><strong>{percent(d.units.pct_refunds)}</strong>
        <span className="tiny muted">{d.units.returned} of {d.units.sold} units</span></div>
      <div className="kpi-card"><span className="kpi-label">Sellable returns</span><strong>{percent(d.units.sellable_pct)}</strong>
        <span className="tiny muted">{d.units.sellable} restocked</span></div>
      {d.totals.map(t => <div key={t.currency} className="kpi-card"><span className="kpi-label">Refunded · {t.currency}</span><strong><MoneyText value={t.refunded} /></strong>
        <span className="tiny muted">COGS restored <MoneyText value={t.cogs_restored} /> · unsellable loss <MoneyText value={t.unsellable_loss} /></span></div>)}
    </section>}
    <section className="panel data-table" aria-label="Refunds">
      <div className="table-scroll"><table><caption className="sr-only">Refund lines</caption>
        <thead><tr><th scope="col">Order</th><th scope="col">Booked</th><th scope="col">Return</th><th scope="col" className="numeric">Units</th>
          <th scope="col" className="numeric">Refund principal</th><th scope="col" className="numeric">Shipping</th><th scope="col" className="numeric">Unit cost</th>
          <th scope="col" className="numeric">COGS restored</th><th scope="col" className="numeric">Unsellable loss</th></tr></thead>
        <tbody>{(d?.items ?? []).map(r => <tr key={r.id}><th scope="row">{r.order ?? '—'}<span className="tiny muted block">{r.store}{r.sku ? ` · ${r.sku}` : ''}</span></th>
          <td>{r.day}</td><td className="tiny">{CONDITION[r.condition] ?? r.condition}{r.reason ? <span className="block muted">{r.reason}</span> : null}</td>
          <td className="numeric">{r.qty}</td><td className="numeric"><MoneyText value={r.principal} /></td><td className="numeric"><MoneyText value={r.shipping} /></td>
          <td className="numeric"><MoneyText value={r.unit_cost} /></td><td className="numeric"><MoneyText value={r.cogs_restored} /></td>
          <td className="numeric"><MoneyText value={r.unsellable_loss} /></td></tr>)}
          {!data.loading && !d?.items.length && <tr><td colSpan={9}><EmptyState title="No refunds in this period" detail="Refunds appear here by their booking day." /></td></tr>}
        </tbody></table></div>
      <div className="table-footer"><span>A restocked return gives its cost back to stock; an unsellable or pending one keeps its cost as a loss
        (less any recovery share set on the product).</span></div>
    </section>
    <section className="panel data-table" aria-label="Refund settings">
      <div className="table-toolbar"><h2 className="panel-title">Refund settings per store</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Refund settings</caption>
        <thead><tr><th scope="col">Store</th><th scope="col">Book refunds in the month of</th><th scope="col">Give COGS back for</th></tr></thead>
        <tbody>{(stores.data?.stores ?? []).filter(s => s.channel !== 'b2b').map(s => <tr key={s.id}><th scope="row">{s.name}</th>
          <td><select aria-label={`Booking for ${s.name}`} disabled={p.readOnly || busy} value={s.refund_booking} onChange={e => void run(() =>
            send('PUT', `/stores/${s.id}/refund-settings`, p.workspace, p.csrf, { revision: s.revision, refund_booking: e.target.value,
              refunded_cogs_policy: s.refunded_cogs_policy }))}><option value="refund_date">The refund</option><option value="order_date">The original order</option></select></td>
          <td><select aria-label={`COGS policy for ${s.name}`} disabled={p.readOnly || busy} value={s.refunded_cogs_policy} onChange={e => void run(() =>
            send('PUT', `/stores/${s.id}/refund-settings`, p.workspace, p.csrf, { revision: s.revision, refund_booking: s.refund_booking,
              refunded_cogs_policy: e.target.value }))}><option value="only_restocked">Restocked returns only</option><option value="zero_for_all">Every refunded item</option></select></td></tr>)}
        </tbody></table></div>
    </section>
  </>;
}
