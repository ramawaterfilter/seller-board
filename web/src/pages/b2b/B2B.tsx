import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { Plus, Save, TriangleAlert } from 'lucide-react';
import { EmptyState, ErrorState } from '../../components/ui';
import { send } from '../../costsApi';
import { useApiGet, type MoneyValue } from '../../profitApi';
import { MoneyText } from '../../components/atoms/Money';
import { useRunner } from '../../hooks/useRunner';

/* B2B (WP-31 slice 31a): customer master (SCR-122) and invoice entry (SCR-123). Documents are
   recorded only: no IRN, e-way bill or GST return is generated or filed. All amounts and GST are
   computed by the API; this page never does money arithmetic. */
export interface B2BProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string;
  canWrite: boolean; canApprove: boolean;
}
export interface Lookups {
  user_id: string;
  entities: { id: string; name: string; country: string; state_code: string | null; b2b_store_id: string | null }[];
  states: { code: string; name: string }[];
  territories: { id: string; legal_entity_id: string; code: string; name: string }[];
  salespeople: { id: string; legal_entity_id: string; code: string; display_name: string }[];
  warehouses: { id: string; code: string; name: string }[];
  variants: { id: string; sku: string; title: string }[];
  series: { id: string; legal_entity_id: string; entity: string; fy: string; doc_type: string; prefix: string;
    pad_width: number; next_no: number; numbering_mode: 'external' | 'internal' }[];
}
interface Customer {
  id: string; legal_entity_id: string; entity: string; customer_code: string; legal_name: string; customer_type: string;
  gst_registration_type: string; gstin: string | null; state_code: string | null; place_of_supply_default: string | null;
  credit_terms_days: number; credit_limit: string | null; territory: string | null; salesperson: string | null;
  posted_invoices: number; billed_net: string; last_invoice: string | null; status: string; revision: number;
}
export const AMOUNT = '^\\d{1,14}(\\.\\d{1,4})?$';
export const inr = (amount: string | null | undefined): MoneyValue | null => (amount == null ? null : { amount, currency: 'INR' });
export const TYPES: [string, string][] = [['distributor', 'Distributor'], ['dealer', 'Dealer'], ['institution', 'Institution'], ['intercompany', 'Intercompany']];

export function Preview() {
  return <section className="panel"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents." /></section>;
}
export function RecordOnly() {
  return <p className="tiny muted">Records only: the app never generates an e-invoice (IRN) or e-way bill and never files GST returns.
    GST rates come from the approved rate master (Tax masters) and are not CA-confirmed.</p>;
}
export function ReadOnlyNote({ on }: { on: boolean }) {
  return on ? <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
    Read only here: changes on this screen need the B2B maker role (b2b.write), outside demo workspaces.</div> : null;
}
export function useLookups(p: B2BProps) {
  return useApiGet<Lookups>(p.preview || !p.workspace ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
}

export function Customers(p: B2BProps) {
  const list = useApiGet<{ items: Customer[]; unmasked: boolean }>(p.preview || !p.workspace ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const lk = useLookups(p);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); lk.retry(); });
  const blank = { legal_entity_id: '', customer_code: '', legal_name: '', customer_type: 'distributor', gst_registration_type: 'regular',
    gstin: '', state_code: '', credit_terms_days: '30', credit_limit: '', territory_id: '', salesperson_id: '', counterparty_legal_entity_id: '' };
  const [d, setD] = useState(blank);
  const [terr, setTerr] = useState({ code: '', name: '' });
  if (p.preview) return <Preview />;
  const entity = d.legal_entity_id || lk.data?.entities.find(e => e.b2b_store_id)?.id || lk.data?.entities[0]?.id || '';
  const set = (k: keyof typeof blank) => (e: { target: { value: string } }) => setD({ ...d, [k]: e.target.value });
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/b2b/customers', p.workspace, p.csrf, {
      legal_entity_id: entity, customer_code: d.customer_code.toUpperCase(), legal_name: d.legal_name, customer_type: d.customer_type,
      gst_registration_type: d.gst_registration_type, gstin: d.gstin.toUpperCase() || null, state_code: d.state_code || null,
      place_of_supply_default: d.state_code || null, credit_terms_days: Number(d.credit_terms_days),
      credit_limit: d.credit_limit || null, territory_id: d.territory_id || null, salesperson_id: d.salesperson_id || null,
      counterparty_legal_entity_id: d.customer_type === 'intercompany' ? d.counterparty_legal_entity_id || null : null,
    })).then(ok => { if (ok) setD(blank); });
  }
  const items = list.data?.items ?? [];
  return <>
    <ReadOnlyNote on={!p.canWrite} />
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    <section className="panel data-table b2b-table" aria-label="B2B customers">
      <div className="table-toolbar"><h2 className="panel-title">Customers</h2>
        <span className="tiny muted">{list.data?.unmasked ? 'GSTIN shown in full' : 'GSTIN and PAN masked (needs tax identifier access)'}</span></div>
      <div className="table-scroll"><table><caption className="sr-only">B2B customer master</caption>
        <thead><tr><th scope="col">Customer</th><th scope="col">Type</th><th scope="col">GSTIN</th><th scope="col">State</th>
          <th scope="col" className="numeric">Terms</th><th scope="col" className="numeric">Credit limit</th><th scope="col">Territory · salesperson</th>
          <th scope="col" className="numeric">Posted invoices</th><th scope="col" className="numeric">Billed (net of credit notes)</th><th scope="col">Status</th></tr></thead>
        <tbody>{items.map(c => <tr key={c.id}>
          <th scope="row">{c.legal_name}<span className="tiny muted block">{c.customer_code}</span></th>
          <td>{TYPES.find(([k]) => k === c.customer_type)?.[1]}</td><td className="tiny">{c.gstin ?? 'Not recorded'}</td>
          <td>{c.state_code ?? '—'}</td><td className="numeric">{c.credit_terms_days} days</td>
          <td className="numeric"><MoneyText value={inr(c.credit_limit)} /></td>
          <td className="tiny">{c.territory ?? 'Unassigned'}{c.salesperson ? ` · ${c.salesperson}` : ''}</td>
          <td className="numeric">{c.posted_invoices}</td><td className="numeric"><MoneyText value={inr(c.billed_net)} /></td>
          <td>{c.status === 'active' ? 'Active' : c.status === 'on_hold' ? 'On hold' : 'Archived'}</td></tr>)}
          {!list.loading && !items.length && <tr><td colSpan={10}><EmptyState title="No B2B customers" detail="Add distributors, dealers and institutions you invoice." /></td></tr>}
        </tbody></table></div>
      <div className="table-footer"><span>Outstanding balances and available credit appear once receipts are recorded (Collections, next slice).</span></div>
    </section>
    {p.canWrite && <form className="panel batch-form" onSubmit={submit} aria-label="Add customer">
      <h2 className="panel-title">Add customer</h2>
      <label className="topbar-field"><span>Selling entity</span><select value={entity} onChange={set('legal_entity_id')}>
        {(lk.data?.entities ?? []).map(e => <option key={e.id} value={e.id}>{e.name}</option>)}</select></label>
      <label className="topbar-field"><span>Code</span><input required pattern="^[A-Za-z0-9][A-Za-z0-9-]{0,19}$" value={d.customer_code} onChange={set('customer_code')} /></label>
      <label className="topbar-field wide-field"><span>Legal name</span><input required maxLength={160} value={d.legal_name} onChange={set('legal_name')} /></label>
      <label className="topbar-field"><span>Type</span><select value={d.customer_type} onChange={set('customer_type')}>
        {TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      {d.customer_type === 'intercompany' && <label className="topbar-field"><span>Group entity</span>
        <select required value={d.counterparty_legal_entity_id} onChange={set('counterparty_legal_entity_id')}><option value="">Choose…</option>
          {(lk.data?.entities ?? []).filter(e => e.id !== entity).map(e => <option key={e.id} value={e.id}>{e.name}</option>)}</select></label>}
      <label className="topbar-field"><span>GST registration</span><select value={d.gst_registration_type} onChange={set('gst_registration_type')}>
        <option value="regular">Regular</option><option value="composition">Composition</option><option value="unregistered">Unregistered</option>
        <option value="sez">SEZ unit</option><option value="overseas">Overseas</option></select></label>
      <label className="topbar-field"><span>GSTIN</span><input pattern="^[0-9]{2}[A-Za-z0-9]{13}$" required={['regular', 'composition', 'sez'].includes(d.gst_registration_type)}
        value={d.gstin} onChange={set('gstin')} /></label>
      <label className="topbar-field"><span>State</span><select value={d.state_code} onChange={set('state_code')}><option value="">—</option>
        {(lk.data?.states ?? []).map(s => <option key={s.code} value={s.code}>{s.code} · {s.name}</option>)}</select></label>
      <label className="topbar-field"><span>Terms (days)</span><input required inputMode="numeric" pattern="^\d{1,3}$" value={d.credit_terms_days} onChange={set('credit_terms_days')} /></label>
      <label className="topbar-field"><span>Credit limit (INR)</span><input inputMode="decimal" pattern={AMOUNT} value={d.credit_limit} onChange={set('credit_limit')} /></label>
      <label className="topbar-field"><span>Territory</span><select value={d.territory_id} onChange={set('territory_id')}><option value="">Unassigned</option>
        {(lk.data?.territories ?? []).filter(t => t.legal_entity_id === entity).map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
      <label className="topbar-field"><span>Salesperson</span><select value={d.salesperson_id} onChange={set('salesperson_id')}><option value="">Unassigned</option>
        {(lk.data?.salespeople ?? []).filter(s => s.legal_entity_id === entity).map(s => <option key={s.id} value={s.id}>{s.display_name}</option>)}</select></label>
      <button type="submit" className="primary-button" disabled={busy || !entity}><Plus size={16} aria-hidden="true" />Add customer</button>
      <p className="tiny muted">GSTINs are checked for format, checksum and state. They are business identifiers and stay masked for users without tax identifier access.</p>
    </form>}
    {p.canWrite && <form className="panel batch-form" aria-label="Add territory" onSubmit={e => { e.preventDefault();
      void run(() => send('POST', '/b2b/territories', p.workspace, p.csrf, { legal_entity_id: entity, code: terr.code.toUpperCase(), name: terr.name }))
        .then(ok => { if (ok) setTerr({ code: '', name: '' }); }); }}>
      <h2 className="panel-title">Add territory</h2>
      <label className="topbar-field"><span>Territory code</span><input required pattern="^[A-Za-z0-9][A-Za-z0-9-]{0,19}$" value={terr.code} onChange={e => setTerr({ ...terr, code: e.target.value })} /></label>
      <label className="topbar-field wide-field"><span>Territory name</span><input required maxLength={80} value={terr.name} onChange={e => setTerr({ ...terr, name: e.target.value })} /></label>
      <button type="submit" className="secondary-button" disabled={busy || !entity}>Add territory</button>
    </form>}
  </>;
}

interface LineDraft { variant_id: string; hsn: string; qty: string; list_price: string; disc_pct: string; warehouse_id: string; foc: boolean }

export function InvoiceEntry(p: B2BProps & { onSaved: (id: string) => void }) {
  const lk = useLookups(p);
  const customers = useApiGet<{ items: Customer[] }>(p.preview || !p.workspace ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired);
  const line = (): LineDraft => ({ variant_id: '', hsn: '', qty: '1', list_price: '', disc_pct: '0', warehouse_id: '', foc: false });
  const [h, setH] = useState({ customer_id: '', doc_date: '', place_of_supply: '', export_mode: '', invoice_discount: '0',
    freight_charged: '0', freight_borne: '0', external_ref_type: '', external_ref: '', notes: '', currency: 'USD', fx_rate: '' });
  const [lines, setLines] = useState<LineDraft[]>([line()]);
  if (p.preview) return <Preview />;
  const active = (customers.data?.items ?? []).filter(c => c.status === 'active');
  const customer = active.find(c => c.id === h.customer_id);
  const setLine = (i: number, patch: Partial<LineDraft>) => setLines(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      const made = await send<{ id: string }>('POST', '/b2b/invoices', p.workspace, p.csrf, {
        customer_id: h.customer_id, doc_date: h.doc_date, place_of_supply: h.place_of_supply || null,
        export_mode: h.export_mode || null, ...(h.export_mode.startsWith('export') ? { currency: h.currency, fx_rate: h.fx_rate } : {}),
        invoice_discount: h.invoice_discount || '0', freight_charged: h.freight_charged || '0',
        freight_borne: h.freight_borne || '0', external_ref_type: h.external_ref ? h.external_ref_type || 'customer_po' : null,
        external_ref: h.external_ref || null, notes: h.notes || null,
        lines: lines.map(l => ({ ...l, disc_pct: new Decimal(l.disc_pct || '0').div(100).toString() })),
      });
      p.onSaved(made.id);
    });
  }
  if (!p.canWrite) return <><ReadOnlyNote on /><RecordOnly /></>;
  return <form className="panel batch-form" onSubmit={submit} aria-label="New invoice">
    {(error || customers.error || lk.error) && <ErrorState message={error || customers.error || lk.error!} />}
    <h2 className="panel-title">New B2B invoice · draft</h2>
    <label className="topbar-field wide-field"><span>Customer</span><select required value={h.customer_id}
      onChange={e => setH({ ...h, customer_id: e.target.value, place_of_supply: '' })}><option value="">Choose…</option>
      {active.map(c => <option key={c.id} value={c.id}>{c.legal_name} · {c.customer_code}</option>)}</select></label>
    <label className="topbar-field"><span>Invoice date</span><input type="date" required value={h.doc_date} onChange={e => setH({ ...h, doc_date: e.target.value })} /></label>
    {!h.export_mode.startsWith('export') && <label className="topbar-field"><span>Place of supply</span><select value={h.place_of_supply} onChange={e => setH({ ...h, place_of_supply: e.target.value })}>
      <option value="">{customer?.place_of_supply_default || customer?.state_code ? `Customer default (${customer.place_of_supply_default ?? customer.state_code})` : 'Customer default'}</option>
      {(lk.data?.states ?? []).map(s => <option key={s.code} value={s.code}>{s.code} · {s.name}</option>)}</select></label>}
    <label className="topbar-field"><span>Supply</span><select value={h.export_mode} onChange={e => setH({ ...h, export_mode: e.target.value })}>
      <option value="">Domestic</option><option value="sez_lut">SEZ under LUT (zero-rated)</option><option value="sez_igst">SEZ with IGST</option>
      <option value="export_lut">Export under LUT (zero-rated)</option><option value="export_igst">Export with IGST</option></select></label>
    {h.export_mode.startsWith('export') && <>
      <label className="topbar-field"><span>Invoice currency</span><select value={h.currency} onChange={e => setH({ ...h, currency: e.target.value })}>
        {['USD', 'GBP', 'EUR', 'INR'].map(c => <option key={c}>{c}</option>)}</select></label>
      <label className="topbar-field"><span>Rate to INR on invoice date</span><input required={h.currency !== 'INR'} inputMode="decimal"
        pattern="^\d{1,10}(\.\d{1,10})?$" value={h.fx_rate} onChange={e => setH({ ...h, fx_rate: e.target.value.trim() })} /></label></>}
    <label className="topbar-field"><span>Reference type</span><select value={h.external_ref_type} onChange={e => setH({ ...h, external_ref_type: e.target.value })}>
      <option value="customer_po">Customer PO</option><option value="shopify_draft_order">Shopify draft order</option>
      <option value="amazon_business_order">Amazon Business order</option><option value="legacy_invoice">Legacy invoice</option><option value="other">Other</option></select></label>
    <label className="topbar-field"><span>Reference</span><input maxLength={60} pattern="^[A-Za-z0-9/_. -]+$" value={h.external_ref} onChange={e => setH({ ...h, external_ref: e.target.value })} /></label>
    <fieldset className="wide-field b2b-lines"><legend className="tiny">Lines (prices before GST)</legend>
      {lines.map((l, i) => <div key={i} className="batch-form b2b-line">
        <label className="topbar-field wide-field"><span>Product</span><select required value={l.variant_id} onChange={e => setLine(i, { variant_id: e.target.value })}>
          <option value="">Choose…</option>{(lk.data?.variants ?? []).map(v => <option key={v.id} value={v.id}>{v.sku} · {v.title}</option>)}</select></label>
        <label className="topbar-field"><span>HSN</span><input required pattern="^\d{4}(\d{2}){0,2}$" value={l.hsn} onChange={e => setLine(i, { hsn: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Qty</span><input required inputMode="decimal" pattern="^\d{1,10}(\.\d{1,4})?$" value={l.qty} onChange={e => setLine(i, { qty: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>List price</span><input required inputMode="decimal" pattern={AMOUNT} value={l.list_price} onChange={e => setLine(i, { list_price: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Discount %</span><input inputMode="decimal" pattern="^(100|\d{1,2}(\.\d{1,4})?)$" value={l.disc_pct} onChange={e => setLine(i, { disc_pct: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Warehouse</span><select required value={l.warehouse_id} onChange={e => setLine(i, { warehouse_id: e.target.value })}>
          <option value="">Choose…</option>{(lk.data?.warehouses ?? []).map(w => <option key={w.id} value={w.id}>{w.code}</option>)}</select></label>
        <label className="tiny inline-check"><input type="checkbox" checked={l.foc} onChange={e => setLine(i, { foc: e.target.checked })} /> Free of cost</label>
        {lines.length > 1 && <button type="button" className="secondary-button" aria-label={`Remove line ${i + 1}`} onClick={() => setLines(lines.filter((_, j) => j !== i))}>Remove</button>}
      </div>)}
      <button type="button" className="secondary-button" onClick={() => setLines([...lines, line()])}><Plus size={16} aria-hidden="true" />Add line</button>
    </fieldset>
    <label className="topbar-field"><span>Invoice discount</span><input inputMode="decimal" pattern={AMOUNT} value={h.invoice_discount} onChange={e => setH({ ...h, invoice_discount: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Freight charged</span><input inputMode="decimal" pattern={AMOUNT} value={h.freight_charged} onChange={e => setH({ ...h, freight_charged: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Freight borne (cost)</span><input inputMode="decimal" pattern={AMOUNT} value={h.freight_borne} onChange={e => setH({ ...h, freight_borne: e.target.value.trim() })} /></label>
    <label className="topbar-field wide-field"><span>Notes</span><input maxLength={500} value={h.notes} onChange={e => setH({ ...h, notes: e.target.value })} /></label>
    <button type="submit" className="primary-button" disabled={busy}><Save size={16} aria-hidden="true" />Save draft</button>
    <p className="tiny muted">The draft is checked and its GST worked out by the server. Another person approves it and then posts it with its number;
      freight is taxed at the rate of the main line. Posted invoices can only be corrected by a credit note.</p>
    <RecordOnly />
  </form>;
}
