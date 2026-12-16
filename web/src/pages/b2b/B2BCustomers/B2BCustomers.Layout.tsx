import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Button, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { Customer, CustomersProps, Lookups } from './B2BCustomers.Types';

/* B2B customer master (SCR-122; WP-31 slice 31a). Documents are recorded only: no IRN, e-way bill
   or GST return is generated or filed. Amounts come from the API as 4-dp strings. */
const AMOUNT = '^\\d{1,14}(\\.\\d{1,4})?$';
const CODE = '^[A-Za-z0-9][A-Za-z0-9-]{0,19}$';
const inr = (amount: string | null) => (amount == null ? null : { amount, currency: 'INR' });
const TYPES: [string, string][] = [['distributor', 'Distributor'], ['dealer', 'Dealer'], ['institution', 'Institution'], ['intercompany', 'Intercompany']];
const STATUS: Record<string, string> = { active: 'Active', on_hold: 'On hold' };
const FORM = 'grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4';

const COLUMNS: DataColumn<Customer>[] = [
  { key: 'customer', header: 'Customer', rowHeader: true, cell: c => <>{c.legal_name}<Text block tone="muted" size="xs">{c.customer_code}</Text></> },
  { key: 'type', header: 'Type', cell: c => TYPES.find(([k]) => k === c.customer_type)?.[1] },
  { key: 'gstin', header: 'GSTIN', cell: c => <Text size="xs" mono>{c.gstin ?? 'Not recorded'}</Text> },
  { key: 'state', header: 'State', cell: c => c.state_code ?? '—' },
  { key: 'terms', header: 'Terms', align: 'right', cell: c => `${c.credit_terms_days} days` },
  { key: 'limit', header: 'Credit limit', align: 'right', cell: c => <MoneyText value={inr(c.credit_limit)} /> },
  { key: 'owner', header: 'Territory · salesperson', cell: c => <Text size="xs">{c.territory ?? 'Unassigned'}{c.salesperson ? ` · ${c.salesperson}` : ''}</Text> },
  { key: 'posted', header: 'Posted invoices', align: 'right', cell: c => c.posted_invoices },
  { key: 'billed', header: 'Billed (net of credit notes)', align: 'right', cell: c => <MoneyText value={inr(c.billed_net)} /> },
  { key: 'status', header: 'Status', cell: c => STATUS[c.status] ?? 'Archived' },
];

export function Customers(p: CustomersProps) {
  const off = p.preview || !p.workspace;
  const list = useApiGet<{ items: Customer[]; unmasked: boolean }>(off ? null : '/b2b/customers', p.workspace, p.onSessionExpired);
  const lk = useApiGet<Lookups>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); lk.retry(); });
  const blank = { legal_entity_id: '', customer_code: '', legal_name: '', customer_type: 'distributor', gst_registration_type: 'regular',
    gstin: '', state_code: '', credit_terms_days: '30', credit_limit: '', territory_id: '', salesperson_id: '', counterparty_legal_entity_id: '' };
  const [d, setD] = useState(blank);
  const [terr, setTerr] = useState({ code: '', name: '' });
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const entities = lk.data?.entities ?? [];
  const entity = d.legal_entity_id || entities.find(e => e.b2b_store_id)?.id || entities[0]?.id || '';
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
  function addTerritory(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/b2b/territories', p.workspace, p.csrf, { legal_entity_id: entity, code: terr.code.toUpperCase(), name: terr.name }))
      .then(ok => { if (ok) setTerr({ code: '', name: '' }); });
  }

  return <div className="flex flex-col gap-4">
    {!p.canWrite && <Notice tone="warning">Read only here: changes on this screen need the B2B maker role (b2b.write), outside demo workspaces</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    <Panel title="Customers" flush
      description={list.data?.unmasked ? 'GSTIN shown in full' : 'GSTIN and PAN masked (needs tax identifier access)'}
      footer="Outstanding balances and available credit appear once receipts are recorded (Collections, next slice).">
      <DataTable caption="B2B customer master" columns={COLUMNS} rows={list.data?.items ?? []} rowKey={c => c.id}
        loading={list.loading && !list.data} empty={{ title: 'No B2B customers', detail: 'Add distributors, dealers and institutions you invoice.' }} />
    </Panel>
    {p.canWrite && <form onSubmit={submit} aria-label="Add customer"><Panel title="Add customer"
      footer="GSTINs are checked for format, checksum and state. They are business identifiers and stay masked for users without tax identifier access.">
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
        <Field label="GST registration">{c => <Select {...c} value={d.gst_registration_type} onChange={set('gst_registration_type')}>
          <option value="regular">Regular</option><option value="composition">Composition</option><option value="unregistered">Unregistered</option>
          <option value="sez">SEZ unit</option><option value="overseas">Overseas</option></Select>}</Field>
        <Field label="GSTIN">{c => <Input {...c} pattern="^[0-9]{2}[A-Za-z0-9]{13}$"
          required={['regular', 'composition', 'sez'].includes(d.gst_registration_type)} value={d.gstin} onChange={set('gstin')} />}</Field>
        <Field label="State">{c => <Select {...c} value={d.state_code} onChange={set('state_code')}><option value="">—</option>
          {(lk.data?.states ?? []).map(s => <option key={s.code} value={s.code}>{s.code} · {s.name}</option>)}</Select>}</Field>
        <Field label="Terms (days)">{c => <Input {...c} required inputMode="numeric" pattern="^\d{1,3}$" value={d.credit_terms_days} onChange={set('credit_terms_days')} />}</Field>
        <Field label="Credit limit (INR)">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} value={d.credit_limit} onChange={set('credit_limit')} />}</Field>
        <Field label="Territory">{c => <Select {...c} value={d.territory_id} onChange={set('territory_id')}><option value="">Unassigned</option>
          {(lk.data?.territories ?? []).filter(t => t.legal_entity_id === entity).map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</Select>}</Field>
        <Field label="Salesperson">{c => <Select {...c} value={d.salesperson_id} onChange={set('salesperson_id')}><option value="">Unassigned</option>
          {(lk.data?.salespeople ?? []).filter(s => s.legal_entity_id === entity).map(s => <option key={s.id} value={s.id}>{s.display_name}</option>)}</Select>}</Field>
        <div><Button type="submit" disabled={busy || !entity} icon={<Plus size={16} aria-hidden="true" />}>Add customer</Button></div>
      </div>
    </Panel></form>}
    {p.canWrite && <form onSubmit={addTerritory} aria-label="Add territory"><Panel title="Add territory">
      <div className={FORM}>
        <Field label="Territory code">{c => <Input {...c} required pattern={CODE} value={terr.code} onChange={e => setTerr({ ...terr, code: e.target.value })} />}</Field>
        <Field label="Territory name" className="sm:col-span-2">{c => <Input {...c} required maxLength={80} value={terr.name} onChange={e => setTerr({ ...terr, name: e.target.value })} />}</Field>
        <div><Button type="submit" variant="secondary" disabled={busy || !entity}>Add territory</Button></div>
      </div>
    </Panel></form>}
  </div>;
}
