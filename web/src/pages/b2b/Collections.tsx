import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { EmptyState, ErrorState, StatusBadge } from '../../components/ui';
import { send } from '../../costsApi';
import { useApiGet, type MoneyValue } from '../../profitApi';
import { MoneyText } from '../../components/atoms/Money';
import { percent } from '../../utils/format';
import { useRunner } from '../../hooks/useRunner';
import { AMOUNT, Preview, RecordOnly, inr, useLookups, type B2BProps } from './B2B';

/* Collections (SCR-125; REQ-110, REQ-111) and sales performance (SCR-127; REQ-115). Receipts
   are append-only (a bounced cheque is reversed by a new row); TDS withheld is recoverable, never
   bad debt; amounts come from the API in INR at the invoice rate. ECL and loss rates are
   management estimates; TDS, MSME and FEMA settings are UNVERIFIED until the CA confirms them. */
const BUCKETS = ['0-30', '31-45', '46-60', '61-90', '>90'] as const;
type Bucket = typeof BUCKETS[number];
interface Inv { id: string; doc_no: string; doc_date: string; due_date: string; currency: string; grand_total: string; paid: string; tds: string;
  charges: string; credited: string; customer: string; customer_id: string; outstanding: string; outstanding_inr: string; age_days: number;
  bucket: Bucket; days_overdue: number; msme_flag: boolean | null; expected_tds: string; fx_gain: string; realisation_due_date: string | null;
  realisation_overdue: boolean }
interface Cust { customer_id: string; customer: string; customer_code: string; outstanding: string; overdue: string; dso: string | null;
  ecl: string; credit_limit: string | null; available_credit: string | null; msme_overdue: number; buckets: Record<Bucket, string> }
interface Receipt { id: string; receipt_date: string; mode: string; bank_ref: string | null; amount_received: string; currency: string;
  fx_rate: string; tds_withheld: string; bank_charges: string; reversal_of: string | null; reason: string | null; customer: string;
  reversed: boolean; allocated: string }
interface Aging { as_of: string; invoices: Inv[]; customers: Cust[]; buckets: Record<Bucket, string>; outstanding: string; ecl: string;
  udyam_unknown: boolean; receipts: Receipt[] }
const money = (amount: string | null, currency: string): MoneyValue | null => (amount == null ? null : { amount, currency });

export function Collections(p: B2BProps) {
  const [asOf, setAsOf] = useState('');
  const data = useApiGet<Aging>(p.preview || !p.workspace ? null : `/b2b/receivables${asOf ? `?as_of=${asOf}` : ''}`, p.workspace, p.onSessionExpired);
  const customers = useApiGet<{ items: { id: string; legal_name: string; customer_code: string; status: string }[] }>(
    p.preview || !p.workspace ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, data.retry);
  const blank = { customer_id: '', receipt_date: '', mode: 'bank_transfer', bank_ref: '', amount_received: '', currency: 'INR', fx_rate: '1',
    tds_withheld: '0', bank_charges: '0', invoice_id: '' };
  const [r, setR] = useState(blank);
  if (p.preview) return <Preview />;
  const d = data.data;
  const openFor = (d?.invoices ?? []).filter(i => i.customer_id === r.customer_id && i.outstanding !== '0.0000');
  function submit(e: FormEvent) {
    e.preventDefault();
    const { invoice_id, ...body } = r;
    void run(() => send('POST', '/b2b/receipts', p.workspace, p.csrf, { ...body, bank_ref: body.bank_ref || null,
      allocations: invoice_id ? [{ invoice_id, amount: body.amount_received, tds: body.tds_withheld, bank_charges: body.bank_charges }] : [] }))
      .then(ok => { if (ok) setR(blank); });
  }
  return <>
    {(error || data.error) && <ErrorState message={error || data.error!} />}
    {d && <section className="kpi-grid" aria-label="Receivables summary">
      <div className="kpi-card"><span className="kpi-label">Outstanding</span><strong><MoneyText value={inr(d.outstanding)} /></strong>
        <span className="tiny muted">After receipts, TDS and credit notes · as of {d.as_of}</span></div>
      <div className="kpi-card"><span className="kpi-label">Expected credit loss (estimate)</span><strong><MoneyText value={inr(d.ecl)} /></strong>
        <span className="tiny muted">Bucket × loss rate; TDS never counts as bad debt</span></div>
      <div className="kpi-card"><span className="kpi-label">Overdue invoices</span><strong>{d.invoices.filter(i => i.days_overdue > 0 && i.outstanding !== '0.0000').length}</strong>
        <span className="tiny muted">{d.udyam_unknown ? 'MSME 45-day flag unknown until the seller’s Udyam status is set' : 'MSME 45-day flag uses the seller’s Udyam status'}</span></div>
    </section>}
    <section className="panel data-table b2b-table" aria-label="Aging">
      <div className="table-toolbar"><h2 className="panel-title">Aging by customer</h2>
        <label className="topbar-field"><span>As of</span><input type="date" value={asOf} onChange={e => setAsOf(e.target.value)} /></label></div>
      <div className="table-scroll"><table><caption className="sr-only">Receivables aging by customer</caption>
        <thead><tr><th scope="col">Customer</th>{BUCKETS.map(b => <th key={b} scope="col" className="numeric">{b} days</th>)}
          <th scope="col" className="numeric">Outstanding</th><th scope="col" className="numeric">DSO</th><th scope="col" className="numeric">ECL</th>
          <th scope="col" className="numeric">Available credit</th></tr></thead>
        <tbody>{(d?.customers ?? []).map(c => <tr key={c.customer_id}><th scope="row">{c.customer}<span className="tiny muted block">{c.customer_code}</span></th>
          {BUCKETS.map(b => <td key={b} className="numeric"><MoneyText value={inr(c.buckets[b])} /></td>)}
          <td className="numeric"><MoneyText value={inr(c.outstanding)} /></td><td className="numeric">{c.dso ?? '—'}</td>
          <td className="numeric"><MoneyText value={inr(c.ecl)} /></td><td className="numeric"><MoneyText value={inr(c.available_credit)} /></td></tr>)}
          {d && <tr><th scope="row">Total</th>{BUCKETS.map(b => <td key={b} className="numeric strong-cell"><MoneyText value={inr(d.buckets[b])} /></td>)}
            <td className="numeric strong-cell"><MoneyText value={inr(d.outstanding)} /></td><td /><td className="numeric"><MoneyText value={inr(d.ecl)} /></td><td /></tr>}
          {!data.loading && !d?.customers.length && <tr><td colSpan={10}><EmptyState title="Nothing outstanding" detail="Posted invoices appear here until they are paid." /></td></tr>}
        </tbody></table></div>
    </section>
    <section className="panel data-table b2b-table" aria-label="Open invoices">
      <div className="table-toolbar"><h2 className="panel-title">Invoices</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Invoice receivables</caption>
        <thead><tr><th scope="col">Invoice</th><th scope="col">Customer</th><th scope="col">Due</th><th scope="col" className="numeric">Invoice</th>
          <th scope="col" className="numeric">Received</th><th scope="col" className="numeric">TDS</th><th scope="col" className="numeric">Credits</th>
          <th scope="col" className="numeric">Outstanding</th><th scope="col" className="numeric">Age · overdue</th><th scope="col">Flags</th></tr></thead>
        <tbody>{(d?.invoices ?? []).map(i => <tr key={i.id}><th scope="row">{i.doc_no}<span className="tiny muted block">{i.doc_date}</span></th>
          <td>{i.customer}</td><td>{i.due_date}</td><td className="numeric"><MoneyText value={money(i.grand_total, i.currency)} /></td>
          <td className="numeric"><MoneyText value={money(i.paid, i.currency)} /></td>
          <td className="numeric"><MoneyText value={money(i.tds, i.currency)} />{i.expected_tds !== '0.0000' && <span className="tiny muted block">expected <MoneyText value={inr(i.expected_tds)} /></span>}</td>
          <td className="numeric"><MoneyText value={money(i.credited, i.currency)} /></td>
          <td className="numeric"><MoneyText value={money(i.outstanding, i.currency)} /></td>
          <td className="numeric">{i.age_days} d{i.days_overdue > 0 && <span className="tiny block">{i.days_overdue} d overdue</span>}</td>
          <td className="tiny">{i.msme_flag === true && <StatusBadge tone="warning" label="MSME 45-day" />}
            {i.realisation_overdue && <StatusBadge tone="danger" label="Export not realised" />}
            {i.realisation_due_date && !i.realisation_overdue && <span className="block">Realise by {i.realisation_due_date}</span>}
            {i.fx_gain !== '0.0000' && <span className="block">FX difference <MoneyText value={inr(i.fx_gain)} /></span>}</td></tr>)}
          {!data.loading && !d?.invoices.length && <tr><td colSpan={10}><EmptyState title="No posted invoices" detail="Receivables start when an invoice is posted." /></td></tr>}
        </tbody></table></div>
    </section>
    {p.canWrite && <form className="panel batch-form" onSubmit={submit} aria-label="Record receipt">
      <h2 className="panel-title">Record receipt</h2>
      <label className="topbar-field wide-field"><span>Customer</span><select required value={r.customer_id} onChange={e => setR({ ...r, customer_id: e.target.value, invoice_id: '' })}>
        <option value="">Choose…</option>{(customers.data?.items ?? []).map(c => <option key={c.id} value={c.id}>{c.legal_name} · {c.customer_code}</option>)}</select></label>
      <label className="topbar-field"><span>Date</span><input type="date" required value={r.receipt_date} onChange={e => setR({ ...r, receipt_date: e.target.value })} /></label>
      <label className="topbar-field"><span>Mode</span><select value={r.mode} onChange={e => setR({ ...r, mode: e.target.value })}>
        <option value="bank_transfer">Bank transfer</option><option value="cheque">Cheque</option><option value="upi">UPI</option>
        <option value="card">Card</option><option value="cash">Cash</option><option value="other">Other</option></select></label>
      <label className="topbar-field"><span>Bank reference</span><input maxLength={60} value={r.bank_ref} onChange={e => setR({ ...r, bank_ref: e.target.value })} /></label>
      <label className="topbar-field"><span>Amount received</span><input required inputMode="decimal" pattern={AMOUNT} value={r.amount_received} onChange={e => setR({ ...r, amount_received: e.target.value.trim() })} /></label>
      <label className="topbar-field"><span>Currency</span><select value={r.currency} onChange={e => setR({ ...r, currency: e.target.value, fx_rate: e.target.value === 'INR' ? '1' : '' })}>
        {['INR', 'USD', 'GBP', 'EUR'].map(c => <option key={c}>{c}</option>)}</select></label>
      {r.currency !== 'INR' && <label className="topbar-field"><span>Rate to INR</span><input required inputMode="decimal" pattern="^\d{1,10}(\.\d{1,10})?$" value={r.fx_rate} onChange={e => setR({ ...r, fx_rate: e.target.value.trim() })} /></label>}
      <label className="topbar-field"><span>TDS withheld</span><input inputMode="decimal" pattern={AMOUNT} value={r.tds_withheld} onChange={e => setR({ ...r, tds_withheld: e.target.value.trim() })} /></label>
      <label className="topbar-field"><span>Bank charges</span><input inputMode="decimal" pattern={AMOUNT} value={r.bank_charges} onChange={e => setR({ ...r, bank_charges: e.target.value.trim() })} /></label>
      <label className="topbar-field wide-field"><span>Apply to</span><select value={r.invoice_id} onChange={e => setR({ ...r, invoice_id: e.target.value })}>
        <option value="">Oldest open invoices first</option>{openFor.map(i => <option key={i.id} value={i.id}>{i.doc_no} · {i.outstanding} {i.currency} open</option>)}</select></label>
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Record receipt</button>
      <p className="tiny muted">Receipts are never edited; a bounced cheque is reversed by a checker. Foreign-currency receipts record the exchange difference against the invoice rate.</p>
    </form>}
    <section className="panel data-table b2b-table" aria-label="Receipts">
      <div className="table-toolbar"><h2 className="panel-title">Receipts</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Receipts</caption>
        <thead><tr><th scope="col">Receipt</th><th scope="col">Customer</th><th scope="col" className="numeric">Amount</th><th scope="col" className="numeric">TDS</th>
          <th scope="col" className="numeric">Charges</th><th scope="col" className="numeric">Allocated</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(d?.receipts ?? []).map(x => <tr key={x.id}><th scope="row">{x.receipt_date}<span className="tiny muted block">{x.mode.replace('_', ' ')}{x.bank_ref ? ` · ${x.bank_ref}` : ''}</span></th>
          <td>{x.customer}</td><td className="numeric"><MoneyText value={money(x.amount_received, x.currency)} /></td>
          <td className="numeric"><MoneyText value={money(x.tds_withheld, x.currency)} /></td><td className="numeric"><MoneyText value={money(x.bank_charges, x.currency)} /></td>
          <td className="numeric"><MoneyText value={money(x.allocated, x.currency)} /></td>
          <td>{x.reversal_of ? <StatusBadge tone="neutral" label={`Reversal: ${x.reason ?? ''}`} /> : x.reversed ? <StatusBadge tone="danger" label="Reversed" /> : <StatusBadge tone="success" label="Recorded" />}</td>
          <td>{p.canApprove && !x.reversal_of && !x.reversed && <button type="button" className="secondary-button" disabled={busy} aria-label={`Reverse receipt of ${x.receipt_date}`}
            onClick={() => { const why = window.prompt('Why is this receipt reversed?'); if (why) void run(() => send('POST', `/b2b/receipts/${x.id}/reverse`, p.workspace, p.csrf, { reason: why })); }}>Reverse</button>}</td></tr>)}
          {!d?.receipts.length && <tr><td colSpan={8}><EmptyState title="No receipts" detail="Record money received against posted invoices." /></td></tr>}
        </tbody></table></div>
    </section>
    {p.canApprove && <CollectionPolicy {...p} onSaved={data.retry} />}
    <RecordOnly />
  </>;
}

interface Policy { legal_entity_id: string; name: string; dso_window_days: number; ecl_matrix: Record<Bucket, string>; stock_deduction: boolean; revision: number | null }

function CollectionPolicy(p: B2BProps & { onSaved: () => void }) {
  const list = useApiGet<{ items: Policy[] }>(`/b2b/policy`, p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); p.onSaved(); });
  const [edit, setEdit] = useState<Record<string, Policy>>({});
  return <section className="panel" aria-label="Collection policy">
    <div className="table-toolbar"><h2 className="panel-title">Collection policy</h2><span className="tiny muted">Loss rates are management estimates</span></div>
    {error && <ErrorState message={error} />}
    {(list.data?.items ?? []).map(pol => {
      const f = edit[pol.legal_entity_id] ?? pol;
      const set = (patch: Partial<Policy>) => setEdit({ ...edit, [pol.legal_entity_id]: { ...f, ...patch } });
      return <form key={`${pol.legal_entity_id}:${pol.revision}`} className="batch-form b2b-line" aria-label={`Collection policy for ${pol.name}`}
        onSubmit={e => { e.preventDefault(); void run(() => send('PUT', `/b2b/policy/${pol.legal_entity_id}`, p.workspace, p.csrf,
          { revision: pol.revision, dso_window_days: f.dso_window_days, ecl_matrix: f.ecl_matrix, stock_deduction: f.stock_deduction })); }}>
        <strong className="b2b-entity">{pol.name}</strong>
        {BUCKETS.map(b => <label key={b} className="topbar-field"><span>Loss rate {b} days</span><input pattern="^(0(\.\d{1,6})?|1(\.0{1,6})?)$"
          value={f.ecl_matrix[b] ?? ''} onChange={e => set({ ecl_matrix: { ...f.ecl_matrix, [b]: e.target.value.trim() } })} /></label>)}
        <label className="topbar-field"><span>DSO window (days)</span><input inputMode="numeric" pattern="^\d{1,3}$" value={String(f.dso_window_days)}
          onChange={e => set({ dso_window_days: Number(e.target.value) || 0 })} /></label>
        <label className="tiny inline-check"><input type="checkbox" checked={f.stock_deduction} onChange={e => set({ stock_deduction: e.target.checked })} />
          Deduct stock when an invoice is posted</label>
        <button type="submit" className="secondary-button" disabled={busy}>Save policy</button>
      </form>;
    })}
  </section>;
}

interface PerfRow { key: string | null; label: string; invoices: number; net_sales: string; cogs: string | null; free_goods: string | null;
  freight_borne: string; schemes: string; commission: string | null; commission_basis: string | null; collected: string; bank_charges: string;
  contribution: string | null; margin: string | null; realisation: string | null }

export function Performance(p: B2BProps) {
  const [range, setRange] = useState({ from: '', to: '', group: 'salesperson' });
  const query = new URLSearchParams(Object.entries(range).filter(([, v]) => v)).toString();
  const data = useApiGet<{ from: string; to: string; items: PerfRow[]; rules: { id: string; salesperson: string | null; basis: string; rate: string; valid_from: string }[] }>(
    p.preview || !p.workspace ? null : `/b2b/performance?${query}`, p.workspace, p.onSessionExpired);
  const lk = useLookups(p);
  const { busy, error, run } = useRunner(p.onSessionExpired, data.retry);
  const [rule, setRule] = useState({ salesperson_id: '', basis: 'invoiced', rate: '', valid_from: '' });
  if (p.preview) return <Preview />;
  const entity = lk.data?.entities.find(e => e.b2b_store_id)?.id ?? '';
  const cols: [keyof PerfRow, string][] = [['net_sales', 'Net sales'], ['cogs', 'COGS'], ['free_goods', 'Free goods'], ['freight_borne', 'Freight'],
    ['schemes', 'Schemes'], ['commission', 'Commission'], ['bank_charges', 'Bank charges'], ['contribution', 'Contribution']];
  return <>
    {(error || data.error) && <ErrorState message={error || data.error!} />}
    <section className="panel data-table b2b-table" aria-label="Sales performance">
      <div className="table-toolbar"><h2 className="panel-title">Sales performance</h2>
        <label className="topbar-field"><span>From</span><input type="date" value={range.from || data.data?.from || ''} onChange={e => setRange({ ...range, from: e.target.value })} /></label>
        <label className="topbar-field"><span>To</span><input type="date" value={range.to || data.data?.to || ''} onChange={e => setRange({ ...range, to: e.target.value })} /></label>
        <label className="topbar-field"><span>Group by</span><select value={range.group} onChange={e => setRange({ ...range, group: e.target.value })}>
          <option value="salesperson">Salesperson</option><option value="territory">Territory</option><option value="customer">Customer</option></select></label></div>
      <div className="table-scroll"><table><caption className="sr-only">B2B contribution</caption>
        <thead><tr><th scope="col">{range.group === 'customer' ? 'Customer' : range.group === 'territory' ? 'Territory' : 'Salesperson'}</th>
          <th scope="col" className="numeric">Invoices</th>{cols.map(([, l]) => <th key={l} scope="col" className="numeric">{l}</th>)}
          <th scope="col" className="numeric">Margin</th><th scope="col" className="numeric">Price realisation</th></tr></thead>
        <tbody>{(data.data?.items ?? []).map(r => <tr key={`${r.key}`}><th scope="row">{r.label}</th><td className="numeric">{r.invoices}</td>
          {cols.map(([k]) => <td key={k} className="numeric"><MoneyText value={inr(r[k] as string | null)} />
            {k === 'commission' && r.commission_basis && <span className="tiny muted block">{r.commission_basis}</span>}</td>)}
          <td className="numeric">{percent(r.margin)}</td><td className="numeric">{percent(r.realisation)}</td></tr>)}
          {!data.loading && !data.data?.items.length && <tr><td colSpan={12}><EmptyState title="No posted B2B sales" detail="Posted invoices in this period appear here." /></td></tr>}
        </tbody></table></div>
      <div className="table-footer"><span>Ex-GST, INR at the invoice rate. Contribution = net sales − COGS − free goods − freight borne − schemes − commission − bank charges.
        Commission shows only where a rule applies (salesperson view).</span></div>
    </section>
    <section className="panel data-table b2b-table" aria-label="Commission rules">
      <div className="table-toolbar"><h2 className="panel-title">Commission rules</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Commission rules</caption>
        <thead><tr><th scope="col">Salesperson</th><th scope="col">Basis</th><th scope="col" className="numeric">Rate</th><th scope="col">From</th></tr></thead>
        <tbody>{(data.data?.rules ?? []).map(x => <tr key={x.id}><th scope="row">{x.salesperson ?? 'Any salesperson'}</th>
          <td>{x.basis === 'invoiced' ? 'Invoiced net sales' : 'Collected'}</td><td className="numeric">{percent(x.rate, 2)}</td><td>{x.valid_from}</td></tr>)}
          {!data.data?.rules.length && <tr><td colSpan={4}><EmptyState title="No commission rules" detail="Add a rule to show commission." /></td></tr>}
        </tbody></table></div>
      {p.canApprove && <form className="batch-form" aria-label="Add commission rule" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/b2b/commission-rules', p.workspace, p.csrf, { legal_entity_id: entity, salesperson_id: rule.salesperson_id || null,
          basis: rule.basis, rate: rule.rate, valid_from: rule.valid_from })).then(ok => { if (ok) setRule({ ...rule, rate: '' }); }); }}>
        <label className="topbar-field"><span>Salesperson</span><select value={rule.salesperson_id} onChange={e => setRule({ ...rule, salesperson_id: e.target.value })}>
          <option value="">Any salesperson</option>{(lk.data?.salespeople ?? []).map(s => <option key={s.id} value={s.id}>{s.display_name}</option>)}</select></label>
        <label className="topbar-field"><span>Basis</span><select value={rule.basis} onChange={e => setRule({ ...rule, basis: e.target.value })}>
          <option value="invoiced">Invoiced net sales</option><option value="collected">Collected</option></select></label>
        <label className="topbar-field"><span>Rate (0.02 = 2 %)</span><input required pattern="^(0(\.\d{1,6})?|1(\.0{1,6})?)$" value={rule.rate} onChange={e => setRule({ ...rule, rate: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Valid from</span><input type="date" required value={rule.valid_from} onChange={e => setRule({ ...rule, valid_from: e.target.value })} /></label>
        <button type="submit" className="secondary-button" disabled={busy || !entity}>Add rule</button>
      </form>}
    </section>
  </>;
}
