import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Checkbox, formatMoney, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import { BUCKETS, type Aging, type CollectionsProps, type Cust, type Inv, type Policy, type Receipt, type TdsQuarter } from './CollectionsList.Types';

/* Collections (SCR-125; REQ-110, REQ-111). Receipts are append-only (a bounced cheque is reversed
   by a new row); TDS withheld is recoverable, never bad debt; amounts come from the API in the entity
   base currency (INR at the invoice rate for GST entities; the store currency for a VAT entity, CC-002).
   ECL and loss rates are management estimates; TDS, MSME and FEMA settings are
   UNVERIFIED until the CA confirms them. */
const AMOUNT = '^\\d{1,14}(\\.\\d{1,4})?$';
const FORM = 'grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4';
const money = (amount: string | null, currency: string) => (amount == null ? null : { amount, currency });
const inr = (amount: string | null) => money(amount, 'INR');
type Ent = { id: string; tax_regime: string; b2b_currency: string | null };
// Rate target: the entity base currency (store currency for a VAT entity, else INR).
const baseOf = (e?: Ent) => (e?.tax_regime === 'VAT_SELLER' && e.b2b_currency) || 'INR';

type AgingRow = Cust & { total?: boolean };
const strong = (r: AgingRow, v: string | null) => (r.total
  ? <Text weight="medium" tabular><MoneyText value={money(v, r.base_currency)} /></Text> : <MoneyText value={money(v, r.base_currency)} />);
const TDS_BADGE = {
  EXPECTED: <Badge tone="warning" label="TDS expected" />,
  RECEIVED: <Badge tone="success" label="Received" />,
  MISMATCH: <Badge tone="danger" label="Certificate differs" />,
};
const QUARTERS: DataColumn<TdsQuarter>[] = [
  { key: 'customer', header: 'Customer', rowHeader: true, cell: q => <>{q.customer}<Text block tone="muted" size="xs">{q.customer_code}</Text></> },
  { key: 'quarter', header: 'Quarter', cell: q => `FY ${q.fy} Q${q.quarter}`, className: 'whitespace-nowrap' },
  { key: 'withheld', header: 'TDS withheld', align: 'right', cell: q => <><MoneyText value={inr(q.tds_withheld)} />
    <Text block tone="muted" size="xs">{q.receipts} receipts</Text></> },
  { key: 'certificate', header: 'Certificate', cell: q => (q.certificate_no
    ? <>{q.certificate_no}<Text block tone="muted" size="xs">{q.certificate_date}</Text></> : '—') },
  { key: 'amount', header: 'Certificate amount', align: 'right', cell: q => <MoneyText value={inr(q.certificate_amount)} /> },
  { key: 'difference', header: 'Difference', align: 'right', cell: q => <MoneyText value={inr(q.difference)} /> },
  { key: 'status', header: 'Status', cell: q => TDS_BADGE[q.status] },
];
const AGING: DataColumn<AgingRow>[] = [
  { key: 'customer', header: 'Customer', rowHeader: true, cell: c => <>{c.customer}{!c.total && <Text block tone="muted" size="xs">{c.customer_code}</Text>}</> },
  ...BUCKETS.map((b): DataColumn<AgingRow> => ({ key: b, header: `${b} days`, align: 'right', cell: c => strong(c, c.buckets[b]) })),
  { key: 'outstanding', header: 'Outstanding', align: 'right', cell: c => strong(c, c.outstanding) },
  { key: 'dso', header: 'DSO', align: 'right', cell: c => (c.total ? '' : c.dso ?? '—') },
  { key: 'ecl', header: 'Expected loss', align: 'right', cell: c => strong(c, c.ecl) },
  { key: 'available', header: 'Available credit', align: 'right', cell: c => (c.total ? '' : <MoneyText value={money(c.available_credit, c.base_currency)} />) },
];
const INVOICES: DataColumn<Inv>[] = [
  { key: 'invoice', header: 'Invoice', rowHeader: true, cell: i => <>{i.doc_no}<Text block tone="muted" size="xs">{i.doc_date}</Text></> },
  { key: 'customer', header: 'Customer', cell: i => i.customer },
  { key: 'due', header: 'Due', cell: i => i.due_date, className: 'whitespace-nowrap' },
  { key: 'total', header: 'Invoice', align: 'right', cell: i => <MoneyText value={money(i.grand_total, i.currency)} /> },
  { key: 'paid', header: 'Received', align: 'right', cell: i => <MoneyText value={money(i.paid, i.currency)} /> },
  { key: 'tds', header: 'TDS', align: 'right', cell: i => <><MoneyText value={money(i.tds, i.currency)} />
    {i.expected_tds !== '0.0000' && <Text block tone="muted" size="xs">expected <MoneyText value={inr(i.expected_tds)} /></Text>}</> },
  { key: 'credited', header: 'Credits', align: 'right', cell: i => <MoneyText value={money(i.credited, i.currency)} /> },
  { key: 'outstanding', header: 'Outstanding', align: 'right', cell: i => <MoneyText value={money(i.outstanding, i.currency)} /> },
  { key: 'age', header: 'Age · overdue', align: 'right', cell: i => <>{i.age_days} d{i.days_overdue > 0 && <Text block size="xs">{i.days_overdue} d overdue</Text>}</> },
  { key: 'flags', header: 'Flags', cell: i => <div className="flex flex-col items-start gap-1">
    {i.msme_flag === true && <Badge tone="warning" label="MSME 45-day" />}
    {i.realisation_overdue && <Badge tone="danger" label="Export not realised" />}
    {i.realisation_due_date && !i.realisation_overdue && <Text size="xs">Realise by {i.realisation_due_date}</Text>}
    {i.fx_gain !== '0.0000' && <Text size="xs">FX difference <MoneyText value={money(i.fx_gain, i.base_currency)} /></Text>}</div> },
];

export function Collections(p: CollectionsProps) {
  const [asOf, setAsOf] = useState('');
  const off = p.preview || !p.workspace;
  const data = useApiGet<Aging>(off ? null : `/b2b/receivables${asOf ? `?as_of=${asOf}` : ''}`, p.workspace, p.onSessionExpired);
  const customers = useApiGet<{ items: { id: string; legal_name: string; customer_code: string; status: string; legal_entity_id?: string; currency?: string }[] }>(
    off ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const lk = useApiGet<{ entities?: Ent[] }>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, data.retry);
  const blank = { customer_id: '', receipt_date: '', mode: 'bank_transfer', bank_ref: '', amount_received: '', currency: 'INR', fx_rate: '',
    tds_withheld: '0', bank_charges: '0', invoice_id: '' };
  const [r, setR] = useState(blank);
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const d = data.data;
  const cust = customers.data?.items.find(x => x.id === r.customer_id);
  const entityOf = (c?: { legal_entity_id?: string }) => lk.data?.entities?.find(e => e.id === c?.legal_entity_id);
  const ent = entityOf(cust);
  const base = baseOf(ent);
  const gst = ent?.tax_regime !== 'VAT_SELLER';  // s.194Q TDS is Indian law: no TDS field on a VAT entity's receipt
  const openFor = (d?.invoices ?? []).filter(i => i.customer_id === r.customer_id && i.outstanding !== '0.0000');
  const trimmed = (k: keyof typeof blank) => (e: { target: { value: string } }) => setR({ ...r, [k]: e.target.value.trim() });
  function submit(e: FormEvent) {
    e.preventDefault();
    const { invoice_id, ...body } = r;
    // Same currency as the base: no rate is sent (the server takes 1); a cleared amount is '0', never ''.
    const tds = gst ? body.tds_withheld || '0' : '0';
    const bank_charges = body.bank_charges || '0';
    void run(() => send('POST', '/b2b/receipts', p.workspace, p.csrf, { ...body, bank_ref: body.bank_ref || null,
      fx_rate: body.currency === base ? undefined : body.fx_rate, tds_withheld: tds, bank_charges,
      allocations: invoice_id ? [{ invoice_id, amount: body.amount_received, tds, bank_charges }] : [] }))
      .then(ok => { if (ok) setR(blank); });
  }
  const totals = Object.entries(d?.by_currency ?? {});
  const agingRows: AgingRow[] = d?.customers.length ? [...d.customers, ...totals.map(([cur, t]): AgingRow => ({ customer_id: `__total:${cur}`,
    customer: totals.length > 1 ? `Total (${cur})` : 'Total', customer_code: '', base_currency: cur, outstanding: t.outstanding, overdue: '', dso: null,
    ecl: t.ecl, credit_limit: null, available_credit: null, msme_overdue: 0, buckets: t.buckets, total: true }))] : [];
  const perCurrency = (k: 'outstanding' | 'ecl') => <>{totals.map(([cur, t], i) => <span key={cur}>{i > 0 && ' · '}<MoneyText value={money(t[k], cur)} /></span>)}</>;
  const receipts: DataColumn<Receipt>[] = [
    { key: 'receipt', header: 'Receipt', rowHeader: true, cell: x => <>{x.receipt_date}
      <Text block tone="muted" size="xs">{x.mode.replace('_', ' ')}{x.bank_ref ? ` · ${x.bank_ref}` : ''}</Text></> },
    { key: 'customer', header: 'Customer', cell: x => x.customer },
    { key: 'amount', header: 'Amount', align: 'right', cell: x => <MoneyText value={money(x.amount_received, x.currency)} /> },
    { key: 'tds', header: 'TDS', align: 'right', cell: x => <MoneyText value={money(x.tds_withheld, x.currency)} /> },
    { key: 'tds_status', header: 'TDS certificate', cell: x => (x.tds_status ? <>{TDS_BADGE[x.tds_status]}
      {x.quarter_certificate_no ? <Text block size="xs">{x.tds_fy} Q{x.tds_quarter} · {x.quarter_certificate_no}</Text>
        : x.certificate_ref && <Text block size="xs">Form {x.tds_form} · {x.certificate_ref} · {x.certificate_date}</Text>}</> : null) },
    { key: 'charges', header: 'Charges', align: 'right', cell: x => <MoneyText value={money(x.bank_charges, x.currency)} /> },
    { key: 'allocated', header: 'Allocated', align: 'right', cell: x => <MoneyText value={money(x.allocated, x.currency)} /> },
    { key: 'status', header: 'Status', cell: x => (x.reversal_of ? <Badge tone="neutral" label={x.reason ? `Reversal: ${x.reason}` : 'Reversal'} />
      : x.reversed ? <Badge tone="danger" label="Reversed" /> : <Badge tone="success" label="Recorded" />) },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: x => p.canApprove && !x.reversal_of && !x.reversed &&
      <Button variant="secondary" disabled={busy} aria-label={`Reverse receipt of ${x.receipt_date}`} onClick={() => {
        const why = window.prompt('Why is this receipt reversed?');
        if (why) void run(() => send('POST', `/b2b/receipts/${x.id}/reverse`, p.workspace, p.csrf, { reason: why }));
      }}>Reverse</Button> },
  ];

  return <div className="flex flex-col gap-4">
    {(error || data.error) && <ErrorState message={error || data.error!} retry={error ? undefined : data.retry} />}
    {d && <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Receivables summary">
      <StatCard label="Outstanding" value={perCurrency('outstanding')} detail={`After receipts, TDS and credit notes · as of ${d.as_of}; one total per entity currency`} />
      <StatCard label="Expected credit loss (estimate)" value={perCurrency('ecl')} detail="Bucket × loss rate; TDS never counts as bad debt" />
      <StatCard label="Overdue invoices" value={d.invoices.filter(i => i.days_overdue > 0 && i.outstanding !== '0.0000').length}
        detail={d.udyam_unknown ? 'MSME 45-day flag unknown until the seller’s Udyam status is set' : 'MSME 45-day flag uses the seller’s Udyam status'} />
      <StatCard label="Expected TDS outstanding" value={<MoneyText value={inr(d.tds.expected)} />}
        detail={<>Withheld, no Form 16A / 26AS yet · received <MoneyText value={inr(d.tds.received)} /></>} />
    </section>}
    <Panel title="Aging by customer" flush actions={<Field label="As of">{c =>
      <Input {...c} type="date" value={asOf} onChange={e => setAsOf(e.target.value)} />}</Field>}>
      <DataTable caption="Receivables aging by customer" columns={AGING} rows={agingRows} rowKey={c => c.customer_id}
        loading={data.loading && !d} empty={{ title: 'Nothing outstanding', detail: 'Posted invoices appear here until they are paid.' }} />
    </Panel>
    <Panel title="Invoices" flush>
      <DataTable caption="Invoice receivables" columns={INVOICES} rows={d?.invoices ?? []} rowKey={i => i.id}
        loading={data.loading && !d} empty={{ title: 'No posted invoices', detail: 'Receivables start when an invoice is posted.' }} />
    </Panel>
    {p.canWrite && <form onSubmit={submit} aria-label="Record receipt"><Panel title="Record receipt"
      footer="Receipts are never edited; a bounced cheque is reversed by a checker. A receipt in another currency than the entity's base currency records the exchange difference against the invoice rate.">
      <div className={FORM}>
        <Field label="Customer" className="sm:col-span-2">{c => <Select {...c} required value={r.customer_id}
          onChange={e => { const c = customers.data?.items.find(x => x.id === e.target.value); const cur = c?.currency ?? 'INR';
            // The rate is typed for every receipt in another currency than the entity base; 1 is never assumed.
            setR({ ...r, customer_id: e.target.value, invoice_id: '', currency: cur, fx_rate: cur === baseOf(entityOf(c)) ? '1' : '' }); }}><option value="">Choose…</option>
          {(customers.data?.items ?? []).map(x => <option key={x.id} value={x.id}>{x.legal_name} · {x.customer_code}</option>)}</Select>}</Field>
        <Field label="Date">{c => <Input {...c} type="date" required value={r.receipt_date} onChange={e => setR({ ...r, receipt_date: e.target.value })} />}</Field>
        <Field label="Mode">{c => <Select {...c} value={r.mode} onChange={e => setR({ ...r, mode: e.target.value })}>
          <option value="bank_transfer">Bank transfer</option><option value="cheque">Cheque</option><option value="upi">UPI</option>
          <option value="card">Card</option><option value="cash">Cash</option><option value="other">Other</option></Select>}</Field>
        <Field label="Bank reference">{c => <Input {...c} maxLength={60} value={r.bank_ref} onChange={e => setR({ ...r, bank_ref: e.target.value })} />}</Field>
        <Field label="Amount received">{c => <Input {...c} required inputMode="decimal" pattern={AMOUNT} value={r.amount_received} onChange={trimmed('amount_received')} />}</Field>
        <Field label="Currency">{c => <Select {...c} value={r.currency} onChange={e => setR({ ...r, currency: e.target.value, fx_rate: e.target.value === base ? '1' : '' })}>
          {[...new Set([base, 'INR', 'USD', 'GBP', 'EUR'])].map(x => <option key={x}>{x}</option>)}</Select>}</Field>
        {r.currency !== base && <Field label={`Rate to ${base}`}>{c => <Input {...c} required inputMode="decimal" pattern="^\d{1,10}(\.\d{1,10})?$"
          value={r.fx_rate} onChange={trimmed('fx_rate')} />}</Field>}
        {gst && <Field label="TDS withheld">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={r.tds_withheld} onChange={trimmed('tds_withheld')} />}</Field>}
        <Field label="Bank charges">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={r.bank_charges} onChange={trimmed('bank_charges')} />}</Field>
        <Field label="Apply to" className="sm:col-span-2">{c => <Select {...c} value={r.invoice_id} onChange={e => setR({ ...r, invoice_id: e.target.value })}>
          <option value="">Oldest open invoices first</option>
          {openFor.map(i => <option key={i.id} value={i.id}>{i.doc_no} · {formatMoney(i.outstanding, i.currency) ?? '—'} open</option>)}</Select>}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Record receipt</Button></div>
      </div>
    </Panel></form>}
    <Panel title="Receipts" flush>
      <DataTable caption="Receipts" columns={receipts} rows={d?.receipts ?? []} rowKey={x => x.id} loading={data.loading && !d}
        empty={{ title: 'No receipts', detail: 'Record money received against posted invoices.' }} />
    </Panel>
    <Panel title="TDS certificates by quarter" flush
      footer="One certificate per customer and financial-year quarter (April to June is Q1). It clears the TDS withheld on that customer's receipts dated in the quarter; a different amount shows as a difference. TDS rates and thresholds are settings, not yet confirmed by the CA.">
      <DataTable caption="TDS certificates by customer and quarter" columns={QUARTERS} rows={d?.tds_quarters ?? []}
        rowKey={q => `${q.customer_id}:${q.fy}:${q.quarter}`} loading={data.loading && !d}
        empty={{ title: 'No TDS withheld', detail: 'Receipts with TDS withheld appear here by quarter.' }} />
    </Panel>
    {p.canWrite && <TdsCertificate {...p} customers={customers.data?.items ?? []} onSaved={data.retry} />}
    {p.canApprove && <CollectionPolicy {...p} onSaved={data.retry} />}
    <Text as="p" size="xs" tone="muted">Records only: the app never generates an e-invoice (IRN) or e-way bill and never files GST returns.
      GST rates come from the approved rate master (Tax masters) and are not CA-confirmed.</Text>
  </div>;
}

/** F-M05 (owner decision 2026-12-17): one TDS certificate (number, date, amount) per customer and
    financial-year quarter. Recorded once. TDS rates and thresholds stay settings, UNVERIFIED until the CA confirms them. */
function TdsCertificate(p: CollectionsProps & { customers: { id: string; legal_name: string; customer_code: string }[]; onSaved: () => void }) {
  const { busy, error, run } = useRunner(p.onSessionExpired, p.onSaved);
  const blank = { customer_id: '', fy: '', quarter: '1', certificate_no: '', certificate_date: '', amount: '' };
  const [c, setC] = useState(blank);
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/b2b/tds-certificates', p.workspace, p.csrf, { ...c, quarter: Number(c.quarter) }))
      .then(ok => { if (ok) setC(blank); });
  }
  const trimmed = (k: keyof typeof blank) => (e: { target: { value: string } }) => setC({ ...c, [k]: e.target.value.trim() });
  return <form onSubmit={submit} aria-label="Record TDS certificate"><Panel title="Record TDS certificate"
    footer="TDS stays expected until the customer's certificate for the quarter is recorded. A certificate is recorded once per customer and quarter.">
    <div className="flex flex-col gap-4">
    {error && <ErrorState message={error} />}
    <div className={FORM}>
      <Field label="Deductor (customer)" className="sm:col-span-2">{f => <Select {...f} required value={c.customer_id}
        onChange={e => setC({ ...c, customer_id: e.target.value })}><option value="">Choose…</option>
        {p.customers.map(x => <option key={x.id} value={x.id}>{x.legal_name} · {x.customer_code}</option>)}</Select>}</Field>
      <Field label="Financial year">{f => <Input {...f} required placeholder="2026-27" pattern="^20\d{2}-\d{2}$" value={c.fy} onChange={trimmed('fy')} />}</Field>
      <Field label="Quarter">{f => <Select {...f} value={c.quarter} onChange={e => setC({ ...c, quarter: e.target.value })}>
        <option value="1">Q1 (Apr–Jun)</option><option value="2">Q2 (Jul–Sep)</option><option value="3">Q3 (Oct–Dec)</option>
        <option value="4">Q4 (Jan–Mar)</option></Select>}</Field>
      <Field label="Certificate number">{f => <Input {...f} required pattern="^[A-Za-z0-9/\-]{1,40}$" value={c.certificate_no} onChange={trimmed('certificate_no')} />}</Field>
      <Field label="Certificate date">{f => <Input {...f} type="date" required value={c.certificate_date}
        onChange={e => setC({ ...c, certificate_date: e.target.value })} />}</Field>
      <Field label="TDS amount on certificate (INR)">{f => <Input {...f} required inputMode="decimal" pattern={AMOUNT} value={c.amount} onChange={trimmed('amount')} />}</Field>
      <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Record certificate</Button></div>
    </div>
    </div>
  </Panel></form>;
}

function CollectionPolicy(p: CollectionsProps & { onSaved: () => void }) {
  const list = useApiGet<{ items: Policy[] }>('/b2b/policy', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); p.onSaved(); });
  const [edit, setEdit] = useState<Record<string, Policy>>({});
  return <Panel title="Collection policy" description="Loss rates are management estimates">
    <div className="flex flex-col gap-6">
      {error && <ErrorState message={error} />}
      {list.error && <ErrorState message={list.error} retry={list.retry} />}
      {list.loading && !list.data && <Text as="p" size="sm" tone="muted">Loading…</Text>}
      {(list.data?.items ?? []).map(pol => {
        const f = edit[pol.legal_entity_id] ?? pol;
        const set = (patch: Partial<Policy>) => setEdit({ ...edit, [pol.legal_entity_id]: { ...f, ...patch } });
        return <form key={`${pol.legal_entity_id}:${pol.revision}`} aria-label={`Collection policy for ${pol.name}`} className="flex flex-col gap-4"
          onSubmit={e => { e.preventDefault(); void run(() => send('PUT', `/b2b/policy/${pol.legal_entity_id}`, p.workspace, p.csrf,
            { revision: pol.revision, dso_window_days: f.dso_window_days, ecl_matrix: f.ecl_matrix, stock_deduction: f.stock_deduction })); }}>
          <Text weight="medium" size="md">{pol.name}</Text>
          <div className={FORM}>
            {BUCKETS.map(b => <Field key={b} label={`Loss rate ${b} days`}>{c => <Input {...c} pattern="^(0(\.\d{1,6})?|1(\.0{1,6})?)$"
              value={f.ecl_matrix[b] ?? ''} onChange={e => set({ ecl_matrix: { ...f.ecl_matrix, [b]: e.target.value.trim() } })} />}</Field>)}
            <Field label="DSO window (days)">{c => <Input {...c} inputMode="numeric" pattern="^\d{1,3}$" value={String(f.dso_window_days)}
              onChange={e => set({ dso_window_days: Number(e.target.value) || 0 })} />}</Field>
            <Checkbox label="Deduct stock when an invoice is posted" checked={f.stock_deduction} onChange={e => set({ stock_deduction: e.target.checked })} />
            <div><Button type="submit" variant="secondary" disabled={busy}>Save policy</Button></div>
          </div>
        </form>;
      })}
    </div>
  </Panel>;
}
