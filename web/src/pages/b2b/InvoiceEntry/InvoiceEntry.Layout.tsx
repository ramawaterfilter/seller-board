import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { Plus, Save } from 'lucide-react';
import { Button, Checkbox, formatMoney, Input, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { EmptyState, ErrorState } from '../../../components/templates';
import { ApiError, send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { CustomerOption, InvoiceEntryProps, LineDraft, Lookups, Quote } from './InvoiceEntry.Types';

/* B2B invoice entry (SCR-123; REQ-107, REQ-111). Documents are recorded only: no IRN, e-way bill
   or GST return is generated or filed. Tax and totals are computed by the API; the only client-side
   arithmetic is the discount % -> fraction conversion, done in decimal.js. CC-002: a VAT_SELLER
   entity's invoice has tax-code lines in the B2B store currency and no GST fields. */
const AMOUNT = '^\\d{1,14}(\\.\\d{1,4})?$';
const FORM = 'grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4';
// Line rows top-align: the list-price hint changes height and must not lift that row's inputs.
const LINE = 'grid items-start gap-4 sm:grid-cols-2 lg:grid-cols-4';
const line = (): LineDraft => ({ variant_id: '', hsn: '', tax_code: 'STD', qty: '1', list_price: '', disc_pct: '0', warehouse_id: '', foc: false });

function RecordOnly() {
  return <Text as="p" size="xs" tone="muted">Records only: the app never generates an e-invoice (IRN) or e-way bill and never files GST returns.
    GST rates come from the approved rate master (Tax masters) and are not CA-confirmed.</Text>;
}

/** List price of a line. Left empty, the server fills it from the customer's price list (F-M01) on
    the invoice date; the tier it will use is shown here. A typed price always wins. */
function ListPrice(p: InvoiceEntryProps & { line: LineDraft; customerId: string; docDate: string; fromList: boolean;
  onChange: (v: string) => void }) {
  const { line: l } = p;
  const ask = p.fromList && !l.list_price && l.variant_id && p.docDate && /^\d{1,10}(\.\d{1,4})?$/.test(l.qty);
  const q = useApiGet<{ price: Quote | null }>(ask ? `/b2b/price-lists/quote?${new URLSearchParams({
    customer_id: p.customerId, variant_id: l.variant_id, qty: l.qty, doc_date: p.docDate })}` : null, p.workspace, p.onSessionExpired);
  const price = ask ? q.data?.price : undefined;
  const hint = !ask ? undefined : q.loading ? 'Looking up the price list…'
    : q.error ? 'Price list unavailable: enter a price' : price
    ? `From price list ${price.code}: ${formatMoney(price.list_price, price.currency) ?? price.list_price} (from qty ${price.min_qty})`
    : 'No price-list price on this date: enter one';
  return <Field label="List price" hint={hint}>{c => <Input {...c} required={!p.fromList} inputMode="decimal" pattern={AMOUNT}
    value={l.list_price} placeholder={price?.list_price} onChange={e => p.onChange(e.target.value.trim())} />}</Field>;
}

export function InvoiceEntry(p: InvoiceEntryProps) {
  const off = p.preview || !p.workspace;
  const lk = useApiGet<Lookups>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  const customers = useApiGet<{ items: CustomerOption[] }>(off ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired);
  const [h, setH] = useState({ customer_id: '', doc_date: '', place_of_supply: '', export_mode: '', invoice_discount: '0',
    freight_charged: '0', freight_borne: '0', external_ref_type: '', external_ref: '', notes: '', currency: 'USD', fx_rate: '',
    discount_reason: '' });
  const [lines, setLines] = useState<LineDraft[]>([line()]);
  // Asked for once the server says a line discount is above the price list's maximum.
  const [needReason, setNeedReason] = useState(false);
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;
  if (!p.canWrite) return <div className="flex flex-col gap-4">
    <Notice tone="warning">Read only: changes on this screen need the B2B maker role and are not available in demo workspaces</Notice>
    <RecordOnly /></div>;

  const active = (customers.data?.items ?? []).filter(c => c.status === 'active');
  const customer = active.find(c => c.id === h.customer_id);
  const entity = lk.data?.entities.find(e => e.id === customer?.legal_entity_id);
  const vat = entity?.tax_regime === 'VAT_SELLER';
  const tax = vat ? 'VAT' : 'GST';
  const exporting = !vat && h.export_mode.startsWith('export');
  const setLine = (i: number, patch: Partial<LineDraft>) => setLines(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const amount = (k: 'invoice_discount' | 'freight_charged' | 'freight_borne') =>
    (e: { target: { value: string } }) => setH({ ...h, [k]: e.target.value.trim() });
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      const made = await send<{ id: string }>('POST', '/b2b/invoices', p.workspace, p.csrf, {
        discount_reason: h.discount_reason.trim() || null,
        customer_id: h.customer_id, doc_date: h.doc_date, place_of_supply: vat ? null : h.place_of_supply || null,
        export_mode: vat ? null : h.export_mode || null, ...(exporting ? { currency: h.currency, fx_rate: h.fx_rate || null } : {}),
        invoice_discount: h.invoice_discount || '0', freight_charged: h.freight_charged || '0',
        freight_borne: h.freight_borne || '0', external_ref_type: h.external_ref ? h.external_ref_type || 'customer_po' : null,
        external_ref: h.external_ref || null, notes: h.notes || null,
        lines: lines.map(({ hsn, tax_code, ...l }) => ({ ...l, ...(vat ? { tax_code } : { hsn }), list_price: l.list_price || null,
          disc_pct: new Decimal(l.disc_pct || '0').div(100).toString() })),
      }).catch((err: unknown) => {
        if (err instanceof ApiError && err.code === 'DISCOUNT_REASON_REQUIRED') setNeedReason(true);
        throw err;
      });
      p.onSaved(made.id);
    });
  }
  const defaultPos = customer?.place_of_supply_default ?? customer?.state_code;

  return <div className="flex flex-col gap-4">
    {(error || customers.error || lk.error) && <ErrorState message={error || customers.error || lk.error!}
      retry={error ? undefined : () => { customers.retry(); lk.retry(); }} />}
    <form onSubmit={submit} aria-label="New invoice"><Panel title="New B2B invoice · draft"
      footer={`The draft is checked and its ${tax} worked out by the server. Another person approves it and then posts it with its number; freight is taxed at the rate of the main line. Posted invoices can only be corrected by a credit note.`}>
      <div className="flex flex-col gap-4">
        <div className={FORM}>
          <Field label="Customer" className="sm:col-span-2">{c => <Select {...c} required value={h.customer_id}
            onChange={e => setH({ ...h, customer_id: e.target.value, place_of_supply: '' })}><option value="">Choose…</option>
            {active.map(x => <option key={x.id} value={x.id}>{x.legal_name} · {x.customer_code}</option>)}</Select>}</Field>
          <Field label="Invoice date">{c => <Input {...c} type="date" required value={h.doc_date} onChange={e => setH({ ...h, doc_date: e.target.value })} />}</Field>
          {!vat && !exporting && <Field label="Place of supply">{c => <Select {...c} value={h.place_of_supply} onChange={e => setH({ ...h, place_of_supply: e.target.value })}>
            <option value="">{defaultPos ? `Customer default (${defaultPos})` : 'Customer default'}</option>
            {(lk.data?.states ?? []).map(s => <option key={s.code} value={s.code}>{s.code} · {s.name}</option>)}</Select>}</Field>}
          {!vat && <Field label="Supply">{c => <Select {...c} value={h.export_mode} onChange={e => setH({ ...h, export_mode: e.target.value })}>
            <option value="">Domestic</option><option value="sez_lut">SEZ under LUT (zero-rated)</option><option value="sez_igst">SEZ with IGST</option>
            <option value="export_lut">Export under LUT (zero-rated)</option><option value="export_igst">Export with IGST</option></Select>}</Field>}
          {vat && <Field label="Invoice currency" hint="The entity's B2B store currency">{c => <Input {...c} readOnly value={entity?.b2b_currency ?? ''} />}</Field>}
          {exporting && <>
            <Field label="Invoice currency">{c => <Select {...c} value={h.currency} onChange={e => setH({ ...h, currency: e.target.value })}>
              {['USD', 'GBP', 'EUR', 'INR'].map(x => <option key={x}>{x}</option>)}</Select>}</Field>
            <Field label="Rate to INR on invoice date">{c => <Input {...c} required={h.currency !== 'INR'} inputMode="decimal"
              pattern="^\d{1,10}(\.\d{1,10})?$" value={h.fx_rate} onChange={e => setH({ ...h, fx_rate: e.target.value.trim() })} />}</Field></>}
          <Field label="Reference type">{c => <Select {...c} value={h.external_ref_type} onChange={e => setH({ ...h, external_ref_type: e.target.value })}>
            <option value="customer_po">Customer PO</option><option value="shopify_draft_order">Shopify draft order</option>
            <option value="amazon_business_order">Amazon Business order</option><option value="legacy_invoice">Legacy invoice</option>
            <option value="other">Other</option></Select>}</Field>
          <Field label="Reference">{c => <Input {...c} maxLength={60} pattern="^[A-Za-z0-9/_. -]+$" value={h.external_ref}
            onChange={e => setH({ ...h, external_ref: e.target.value })} />}</Field>
        </div>
        <fieldset className="flex min-w-0 flex-col gap-4">
          <legend className="mb-2"><Text size="xs" tone="muted">Lines (prices before {tax})</Text></legend>
          {lines.map((l, i) => <div key={i} role="group" aria-label={`Line ${i + 1}`} className={LINE}>
            {lines.length > 1 && <Text weight="medium" className="sm:col-span-2 lg:col-span-4">Line {i + 1}</Text>}
            <Field label="Product" className="sm:col-span-2">{c => <Select {...c} required value={l.variant_id} onChange={e => setLine(i, { variant_id: e.target.value })}>
              <option value="">Choose…</option>{(lk.data?.variants ?? []).map(v => <option key={v.id} value={v.id}>{v.sku} · {v.title}</option>)}</Select>}</Field>
            {vat
              ? <Field label="Tax code" hint="From the VAT rate master (Tax masters)">{c => <Input {...c} required pattern="^[A-Z0-9_]{1,16}$" value={l.tax_code}
                onChange={e => setLine(i, { tax_code: e.target.value.trim().toUpperCase() })} />}</Field>
              : <Field label="HSN">{c => <Input {...c} required pattern="^\d{4}(\d{2}){0,2}$" value={l.hsn} onChange={e => setLine(i, { hsn: e.target.value.trim() })} />}</Field>}
            <Field label="Qty">{c => <Input {...c} required inputMode="decimal" pattern="^\d{1,10}(\.\d{1,4})?$" value={l.qty}
              onChange={e => setLine(i, { qty: e.target.value.trim() })} />}</Field>
            <ListPrice {...p} line={l} customerId={h.customer_id} docDate={h.doc_date} fromList={!!customer?.price_list_id && !exporting}
              onChange={v => setLine(i, { list_price: v })} />
            <Field label="Discount %">{c => <Input {...c} inputMode="decimal" pattern="^(100|\d{1,2}(\.\d{1,4})?)$" value={l.disc_pct}
              onChange={e => setLine(i, { disc_pct: e.target.value.trim() })} />}</Field>
            <Field label="Warehouse">{c => <Select {...c} required value={l.warehouse_id} onChange={e => setLine(i, { warehouse_id: e.target.value })}>
              <option value="">Choose…</option>{(lk.data?.warehouses ?? []).map(w => <option key={w.id} value={w.id}>{w.code}</option>)}</Select>}</Field>
            <div className="flex flex-wrap items-center justify-between gap-2 sm:col-span-2 lg:col-span-4">
              <Checkbox label="Free of cost" checked={l.foc} onChange={e => setLine(i, { foc: e.target.checked })} />
              {lines.length > 1 && <Button variant="secondary" aria-label={`Remove line ${i + 1}`}
                onClick={() => setLines(lines.filter((_, j) => j !== i))}>Remove</Button>}
            </div>
          </div>)}
          <div><Button variant="secondary" icon={<Plus size={16} aria-hidden="true" />} onClick={() => setLines([...lines, line()])}>Add line</Button></div>
        </fieldset>
        <div className={FORM}>
          <Field label="Invoice discount">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={h.invoice_discount} onChange={amount('invoice_discount')} />}</Field>
          <Field label="Freight charged">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={h.freight_charged} onChange={amount('freight_charged')} />}</Field>
          <Field label="Freight borne (cost)">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={h.freight_borne} onChange={amount('freight_borne')} />}</Field>
          <Field label="Notes" className="sm:col-span-2">{c => <Input {...c} maxLength={500} value={h.notes} onChange={e => setH({ ...h, notes: e.target.value })} />}</Field>
          {needReason && <Field label="Reason for discount above the list maximum" className="sm:col-span-2 lg:col-span-4"
            hint="The checker sees this reason when approving the invoice">{c => <Input {...c} required minLength={3} maxLength={300}
              value={h.discount_reason} onChange={e => setH({ ...h, discount_reason: e.target.value })} />}</Field>}
        </div>
        <div><Button type="submit" loading={busy} icon={<Save size={16} aria-hidden="true" />}>Save draft</Button></div>
        <RecordOnly />
      </div>
    </Panel></form>
  </div>;
}
