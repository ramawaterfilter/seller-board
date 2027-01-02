import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Button, formatMoney, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { ConfirmDelete, Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { Customer, CustomersProps, Lookups, PriceItem, PriceList } from './B2BCustomers.Types';

/* B2B customer master (SCR-122; WP-31 slice 31a). Documents are recorded only: no IRN, e-way bill
   or GST return is generated or filed. Amounts come from the API as 4-dp strings. */
const AMOUNT = '^\\d{1,14}(\\.\\d{1,4})?$';
const CODE = '^[A-Za-z0-9][A-Za-z0-9-]{0,19}$';
const money = (amount: string | null, currency: string) => (amount == null ? null : { amount, currency });
const TYPES: [string, string][] = [['distributor', 'Distributor'], ['dealer', 'Dealer'], ['institution', 'Institution'], ['intercompany', 'Intercompany']];
const STATUS: Record<string, string> = { active: 'Active', on_hold: 'On hold' };
const FORM = 'grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4';

const COLUMNS: DataColumn<Customer>[] = [
  { key: 'customer', header: 'Customer', rowHeader: true, cell: c => <>{c.legal_name}<Text block tone="muted" size="xs">{c.customer_code}</Text></> },
  { key: 'type', header: 'Type', cell: c => TYPES.find(([k]) => k === c.customer_type)?.[1] },
  { key: 'gstin', header: 'GSTIN / VAT no.', cell: c => <Text size="xs" mono>{c.vat_number ?? c.gstin ?? 'Not recorded'}</Text> },
  { key: 'state', header: 'State', cell: c => c.state_code ?? '—' },
  { key: 'terms', header: 'Terms', align: 'right', cell: c => `${c.credit_terms_days} days` },
  { key: 'limit', header: 'Credit limit', align: 'right', cell: c => <MoneyText value={money(c.credit_limit, c.currency)} /> },
  { key: 'price_list', header: 'Price list', cell: c => c.price_list ?? 'None' },
  { key: 'owner', header: 'Territory · salesperson', cell: c => <Text size="xs">{c.territory ?? 'Unassigned'}{c.salesperson ? ` · ${c.salesperson}` : ''}</Text> },
  { key: 'posted', header: 'Posted invoices', align: 'right', cell: c => c.posted_invoices },
  { key: 'billed', header: 'Billed (net of credit notes)', align: 'right', cell: c => <MoneyText value={money(c.billed_net, c.currency)} /> },
  { key: 'status', header: 'Status', cell: c => STATUS[c.status] ?? 'Archived' },
];

export function Customers(p: CustomersProps) {
  const off = p.preview || !p.workspace;
  const list = useApiGet<{ items: Customer[]; unmasked: boolean }>(off ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const lk = useApiGet<Lookups>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  const lists = useApiGet<{ items: PriceList[] }>(off ? null : '/b2b/price-lists', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); lk.retry(); lists.retry(); });
  const blank = { legal_entity_id: '', customer_code: '', legal_name: '', customer_type: 'distributor', gst_registration_type: 'regular',
    gstin: '', vat_number: '', currency: '', state_code: '', credit_terms_days: '30', credit_limit: '', territory_id: '', salesperson_id: '', counterparty_legal_entity_id: '', price_list_id: '' };
  const [d, setD] = useState(blank);
  const [terr, setTerr] = useState({ code: '', name: '' });
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const entities = lk.data?.entities ?? [];
  const entity = d.legal_entity_id || entities.find(e => e.b2b_store_id)?.id || entities[0]?.id || '';
  const ent = entities.find(e => e.id === entity);
  const vat = ent?.tax_regime === 'VAT_SELLER';
  const base = vat ? ent?.b2b_currency ?? '' : 'INR';
  const noStore = vat && !base;  // customers and price lists would be created in the wrong currency
  const currency = d.currency || base;
  const set = (k: keyof typeof blank) => (e: { target: { value: string } }) => setD({ ...d, [k]: e.target.value });
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/b2b/customers', p.workspace, p.csrf, {
      legal_entity_id: entity, customer_code: d.customer_code.toUpperCase(), legal_name: d.legal_name, customer_type: d.customer_type,
      // ponytail: a VAT entity's customer has no GST registration; the API still wants the enum, so 'unregistered'.
      gst_registration_type: vat ? 'unregistered' : d.gst_registration_type, gstin: vat ? null : d.gstin.toUpperCase() || null,
      vat_number: vat ? d.vat_number.trim() || null : null, currency,
      state_code: vat ? null : d.state_code || null, place_of_supply_default: vat ? null : d.state_code || null, credit_terms_days: Number(d.credit_terms_days),
      credit_limit: d.credit_limit || null, territory_id: d.territory_id || null, salesperson_id: d.salesperson_id || null,
      price_list_id: d.price_list_id || null,
      counterparty_legal_entity_id: d.customer_type === 'intercompany' ? d.counterparty_legal_entity_id || null : null,
    })).then(ok => { if (ok) setD(blank); });
  }
  function addTerritory(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/b2b/territories', p.workspace, p.csrf, { legal_entity_id: entity, code: terr.code.toUpperCase(), name: terr.name }))
      .then(ok => { if (ok) setTerr({ code: '', name: '' }); });
  }

  return <div className="flex flex-col gap-4">
    {!p.canWrite && <Notice tone="warning">Read only: changes on this screen need the B2B maker role and are not available in demo workspaces</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={error ? undefined : list.retry} />}
    {noStore && <Notice tone="warning">Add a B2B store for {ent?.name} in Account settings first: its customers and price lists take the store currency.</Notice>}
    <Panel title="Customers" flush
      description={list.data?.unmasked ? 'GSTIN shown in full' : 'GSTIN and PAN masked (needs tax identifier access)'}
      footer="Outstanding balances and available credit are on the Collections screen.">
      <DataTable caption="B2B customer master" columns={COLUMNS} rows={list.data?.items ?? []} rowKey={c => c.id}
        loading={list.loading && !list.data} empty={{ title: 'No B2B customers', detail: 'Add distributors, dealers and institutions you invoice.' }} />
    </Panel>
    {p.canWrite && <form onSubmit={submit} aria-label="Add customer"><Panel title="Add customer"
      footer={vat ? 'VAT numbers are recorded as given (no registry check). Prices and credit limits are in the customer currency.'
        : 'GSTINs are checked for format, checksum and state. They are business identifiers and stay masked for users without tax identifier access.'}>
      <div className={FORM}>
        <Field label="Selling entity">{c => <Select {...c} value={entity} onChange={set('legal_entity_id')}>
          {entities.map(e => <option key={e.id} value={e.id}>{e.name}</option>)}</Select>}</Field>
        <Field label="Code">{c => <Input {...c} required pattern={CODE} value={d.customer_code} onChange={set('customer_code')} />}</Field>
        <Field label="Legal name" className="sm:col-span-2">{c => <Input {...c} required maxLength={160} value={d.legal_name} onChange={set('legal_name')} />}</Field>
        <Field label="Type">{c => <Select {...c} value={d.customer_type} onChange={set('customer_type')}>
          {TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        {d.customer_type === 'intercompany' && <Field label="Group entity">{c => <Select {...c} required
          value={d.counterparty_legal_entity_id} onChange={set('counterparty_legal_entity_id')}><option value="">Choose…</option>
          {entities.filter(e => e.id !== entity).map(e => <option key={e.id} value={e.id}>{e.name}</option>)}</Select>}</Field>}
        {vat && <Field label="VAT number">{c => <Input {...c} maxLength={20} value={d.vat_number} onChange={set('vat_number')} />}</Field>}
        <Field label="Currency" hint={vat ? "The entity's B2B store currency" : undefined}>{c => <Select {...c} value={currency} onChange={set('currency')}>
          {[...new Set([base, 'INR', 'USD', 'GBP', 'EUR'])].filter(Boolean).map(x => <option key={x}>{x}</option>)}</Select>}</Field>
        {!vat && <><Field label="GST registration">{c => <Select {...c} value={d.gst_registration_type} onChange={set('gst_registration_type')}>
          <option value="regular">Regular</option><option value="composition">Composition</option><option value="unregistered">Unregistered</option>
          <option value="sez">SEZ unit</option><option value="overseas">Overseas</option></Select>}</Field>
        <Field label="GSTIN">{c => <Input {...c} pattern="^[0-9]{2}[A-Za-z0-9]{13}$"
          required={['regular', 'composition', 'sez'].includes(d.gst_registration_type)} value={d.gstin} onChange={set('gstin')} />}</Field>
        <Field label="State">{c => <Select {...c} value={d.state_code} onChange={set('state_code')}><option value="">—</option>
          {(lk.data?.states ?? []).map(s => <option key={s.code} value={s.code}>{s.code} · {s.name}</option>)}</Select>}</Field></>}
        <Field label="Terms (days)">{c => <Input {...c} required inputMode="numeric" pattern="^\d{1,3}$" value={d.credit_terms_days} onChange={set('credit_terms_days')} />}</Field>
        <Field label={`Credit limit (${currency})`}>{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={d.credit_limit} onChange={set('credit_limit')} />}</Field>
        <Field label="Territory">{c => <Select {...c} value={d.territory_id} onChange={set('territory_id')}><option value="">Unassigned</option>
          {(lk.data?.territories ?? []).filter(t => t.legal_entity_id === entity).map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</Select>}</Field>
        <Field label="Salesperson">{c => <Select {...c} value={d.salesperson_id} onChange={set('salesperson_id')}><option value="">Unassigned</option>
          {(lk.data?.salespeople ?? []).filter(s => s.legal_entity_id === entity).map(s => <option key={s.id} value={s.id}>{s.display_name}</option>)}</Select>}</Field>
        <Field label="Price list">{c => <Select {...c} value={d.price_list_id} onChange={set('price_list_id')}><option value="">None</option>
          {(lists.data?.items ?? []).filter(l => l.legal_entity_id === entity).map(l => <option key={l.id} value={l.id}>{l.code} · {l.name}</option>)}</Select>}</Field>
        <div><Button type="submit" disabled={busy || !entity || noStore} icon={<Plus size={16} aria-hidden="true" />}>Add customer</Button></div>
      </div>
    </Panel></form>}
    <PriceLists {...p} entity={noStore ? '' : entity} base={base} tax={vat ? 'VAT' : 'GST'} lists={lists.data?.items ?? []} loading={lists.loading && !lists.data}
      variants={lk.data?.variants ?? []} busy={busy} run={run} />
    {p.canWrite && <form onSubmit={addTerritory} aria-label="Add territory"><Panel title="Add territory">
      <div className={FORM}>
        <Field label="Territory code">{c => <Input {...c} required pattern={CODE} value={terr.code} onChange={e => setTerr({ ...terr, code: e.target.value })} />}</Field>
        <Field label="Territory name" className="sm:col-span-2">{c => <Input {...c} required maxLength={80} value={terr.name} onChange={e => setTerr({ ...terr, name: e.target.value })} />}</Field>
        <div><Button type="submit" disabled={busy || !entity} icon={<Plus size={16} aria-hidden="true" />}>Add territory</Button></div>
      </div>
    </Panel></form>}
  </div>;
}

const TIER = (i: PriceItem) => `${i.sku} from ${i.min_qty}: ${formatMoney(i.list_price, i.currency) ?? '—'}`;
const item = (i: PriceItem) => ({ variant_id: i.variant_id, min_qty: i.min_qty, list_price: i.list_price, max_disc_pct: i.max_disc_pct,
  valid_from: i.valid_from, valid_to: i.valid_to });

/** Price lists (F-M01): ex-GST list prices per product and minimum quantity. Invoice entry fills an
    empty list price from the customer's list on the invoice date. Every write sends the revision. */
function PriceLists(p: CustomersProps & { entity: string; base: string; tax: string; lists: PriceList[]; loading: boolean; variants: Lookups['variants'];
  busy: boolean; run: ReturnType<typeof useRunner>['run'] }) {
  const blank = { code: '', name: '', valid_from: '', valid_to: '', list: '', variant_id: '', min_qty: '1', list_price: '' };
  const [f, setF] = useState(blank);
  const set = (k: keyof typeof blank) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value.trim() });
  const tier = { variant_id: f.variant_id, min_qty: f.min_qty, list_price: f.list_price };
  const target = p.lists.find(l => l.id === f.list);
  function submit(e: FormEvent) {
    e.preventDefault();
    void p.run(() => (target
      ? send('PUT', `/b2b/price-lists/${target.id}`, p.workspace, p.csrf, { revision: target.revision, code: target.code,
        name: target.name, currency: target.currency, valid_from: target.valid_from, valid_to: target.valid_to,
        items: [...target.items.map(item), tier] })
      : send('POST', '/b2b/price-lists', p.workspace, p.csrf, { legal_entity_id: p.entity, code: f.code.toUpperCase(),
        name: f.name, currency: p.base, valid_from: f.valid_from, valid_to: f.valid_to || null, items: [tier] })))
      .then(ok => { if (ok) setF(blank); });
  }
  const columns: DataColumn<PriceList>[] = [
    { key: 'list', header: 'Price list', rowHeader: true, cell: l => <>{l.name}<Text block tone="muted" size="xs">{l.code} · {l.entity}</Text></> },
    { key: 'valid', header: 'Valid', cell: l => `${l.valid_from} to ${l.valid_to ?? 'open'}`, className: 'whitespace-nowrap' },
    { key: 'tiers', header: 'Prices before tax', cell: l => (l.items.length
      ? <ul className="flex flex-col gap-1">{l.items.map(i => <li key={`${i.variant_id}:${i.min_qty}:${i.valid_from}`}><Text size="xs">{TIER(i)}</Text></li>)}</ul>
      : 'No prices yet') },
    { key: 'customers', header: 'Customers', align: 'right', cell: l => l.customers },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: l => p.canWrite && <ConfirmDelete name={`price list ${l.code}`}
      busy={p.busy} onConfirm={() => void p.run(() => send('DELETE', `/b2b/price-lists/${l.id}?revision=${l.revision}`, p.workspace, p.csrf))} /> },
  ];
  return <>
    <Panel title="Price lists" flush footer="Invoice entry fills an empty list price from the customer's price list: the highest quantity tier reached on the invoice date. A typed price always wins.">
      <DataTable caption="B2B price lists" columns={columns} rows={p.lists} rowKey={l => l.id} loading={p.loading}
        empty={{ title: 'No price lists', detail: 'Add list prices per product and quantity, then assign a list to customers.' }} />
    </Panel>
    {p.canWrite && <form onSubmit={submit} aria-label="Add price"><Panel title="Add price">
      <div className={FORM}>
        <Field label="Add to list">{c => <Select {...c} value={f.list} onChange={set('list')}><option value="">New price list…</option>
          {p.lists.map(l => <option key={l.id} value={l.id}>{l.code} · {l.name}</option>)}</Select>}</Field>
        {!target && <>
          <Field label="List code">{c => <Input {...c} required pattern={CODE} value={f.code} onChange={set('code')} />}</Field>
          <Field label="List name">{c => <Input {...c} required maxLength={80} value={f.name} onChange={e => setF({ ...f, name: e.target.value })} />}</Field>
          <Field label="Valid from">{c => <Input {...c} type="date" required value={f.valid_from} onChange={set('valid_from')} />}</Field>
          <Field label="Valid to">{c => <Input {...c} type="date" value={f.valid_to} onChange={set('valid_to')} />}</Field>
        </>}
        <Field label="Product" className="sm:col-span-2">{c => <Select {...c} required value={f.variant_id} onChange={set('variant_id')}>
          <option value="">Choose…</option>{p.variants.map(v => <option key={v.id} value={v.id}>{v.sku} · {v.title}</option>)}</Select>}</Field>
        <Field label="From quantity">{c => <Input {...c} required inputMode="decimal" pattern="^\d{1,10}(\.\d{1,4})?$" value={f.min_qty} onChange={set('min_qty')} />}</Field>
        <Field label={`List price (${target?.currency ?? p.base}, before ${p.tax})`}>{c => <Input {...c} required inputMode="decimal" pattern={AMOUNT} value={f.list_price} onChange={set('list_price')} />}</Field>
        <div><Button type="submit" disabled={p.busy || !p.entity} icon={<Plus size={16} aria-hidden="true" />}>Add price</Button></div>
      </div>
    </Panel></form>}
  </>;
}
