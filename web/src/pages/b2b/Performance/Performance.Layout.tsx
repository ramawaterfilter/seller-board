import { useState } from 'react';
import { Plus } from 'lucide-react';
import { Button, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { percent } from '../../../utils/format';
import { useRunner } from '../../../hooks/useRunner';
import type { Lookups, PerfData, PerfRow, PerformanceProps, Rule } from './Performance.Types';

/* Sales performance (SCR-127; REQ-115): B2B contribution by salesperson, territory or customer.
   Every figure comes from the API in the entity's base currency (ex-tax; INR at the invoice rate for
   GST entities, the store currency for a VAT entity, CC-002); this screen does no arithmetic. */
const money = (amount: string | null, currency: string) => (amount == null ? null : { amount, currency });
const GROUP: Record<string, string> = { salesperson: 'Salesperson', territory: 'Territory', customer: 'Customer' };
const MONEY: [keyof PerfRow, string][] = [['net_sales', 'Net sales'], ['cogs', 'COGS'], ['free_goods', 'Free goods'], ['freight_borne', 'Freight'],
  ['schemes', 'Schemes'], ['commission', 'Commission'], ['bank_charges', 'Bank charges'], ['contribution', 'Contribution']];
const RULES: DataColumn<Rule>[] = [
  { key: 'salesperson', header: 'Salesperson', rowHeader: true, cell: x => x.salesperson ?? 'Any salesperson' },
  { key: 'basis', header: 'Basis', cell: x => (x.basis === 'invoiced' ? 'Invoiced net sales' : 'Collected') },
  { key: 'rate', header: 'Rate', align: 'right', cell: x => percent(x.rate, 2) },
  { key: 'from', header: 'From', cell: x => x.valid_from },
];

export function Performance(p: PerformanceProps) {
  const [range, setRange] = useState({ from: '', to: '', group: 'salesperson' });
  const query = new URLSearchParams(Object.entries(range).filter(([, v]) => v)).toString();
  const off = p.preview || !p.workspace;
  const data = useApiGet<PerfData>(off ? null : `/b2b/performance?${query}`, p.workspace, p.onSessionExpired);
  const lk = useApiGet<Lookups>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, data.retry);
  const [rule, setRule] = useState({ salesperson_id: '', basis: 'invoiced', rate: '', valid_from: '' });
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const entity = lk.data?.entities.find(e => e.b2b_store_id)?.id ?? '';
  const columns: DataColumn<PerfRow>[] = [
    { key: 'label', header: GROUP[range.group], rowHeader: true, cell: r => <>{r.label}{data.data?.currency == null && <Text block tone="muted" size="xs">{r.currency}</Text>}</> },
    { key: 'invoices', header: 'Invoices', align: 'right', cell: r => r.invoices },
    ...MONEY.map(([k, header]): DataColumn<PerfRow> => ({ key: k, header, align: 'right', cell: r => <>
      <MoneyText value={money(r[k] as string | null, r.currency)} />
      {k === 'commission' && r.commission_basis && <Text block tone="muted" size="xs">{r.commission_basis}</Text>}</> })),
    { key: 'margin', header: 'Margin', align: 'right', cell: r => percent(r.margin) },
    { key: 'realisation', header: 'Price realisation', align: 'right', cell: r => percent(r.realisation) },
  ];

  return <div className="flex flex-col gap-4">
    {(error || data.error) && <ErrorState message={error || data.error!} retry={error ? undefined : data.retry} />}
    <Panel title="Sales performance" flush
      actions={<>
        <Field label="From">{c => <Input {...c} type="date" value={range.from || data.data?.from || ''} onChange={e => setRange({ ...range, from: e.target.value })} />}</Field>
        <Field label="To">{c => <Input {...c} type="date" value={range.to || data.data?.to || ''} onChange={e => setRange({ ...range, to: e.target.value })} />}</Field>
        <Field label="Group by">{c => <Select {...c} value={range.group} onChange={e => setRange({ ...range, group: e.target.value })}>
          {Object.entries(GROUP).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field></>}
      footer="Ex-tax, in each entity's base currency (INR at the invoice rate for GST entities; the store currency for a VAT entity); rows in different currencies are never summed. Contribution = net sales − COGS − free goods − freight borne − schemes − commission − bank charges. Commission shows only where a rule applies (salesperson view).">
      <DataTable caption="B2B contribution" columns={columns} rows={data.data?.items ?? []} rowKey={r => `${r.key}:${r.currency}`}
        loading={data.loading && !data.data} empty={{ title: 'No posted B2B sales', detail: 'Posted invoices in this period appear here.' }} />
    </Panel>
    <Panel title="Commission rules" flush>
      <DataTable caption="Commission rules" columns={RULES} rows={data.data?.rules ?? []} rowKey={x => x.id} loading={data.loading && !data.data}
        empty={{ title: 'No commission rules', detail: 'Add a rule to show commission.' }} />
      {p.canApprove && <form aria-label="Add commission rule" className="grid items-end gap-4 p-4 sm:grid-cols-2 sm:p-5 lg:grid-cols-5" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/b2b/commission-rules', p.workspace, p.csrf, { legal_entity_id: entity, salesperson_id: rule.salesperson_id || null,
          basis: rule.basis, rate: rule.rate, valid_from: rule.valid_from })).then(ok => { if (ok) setRule({ ...rule, rate: '' }); }); }}>
        <Field label="Salesperson">{c => <Select {...c} value={rule.salesperson_id} onChange={e => setRule({ ...rule, salesperson_id: e.target.value })}>
          <option value="">Any salesperson</option>{(lk.data?.salespeople ?? []).map(s => <option key={s.id} value={s.id}>{s.display_name}</option>)}</Select>}</Field>
        <Field label="Basis">{c => <Select {...c} value={rule.basis} onChange={e => setRule({ ...rule, basis: e.target.value })}>
          <option value="invoiced">Invoiced net sales</option><option value="collected">Collected</option></Select>}</Field>
        <Field label="Rate (0.02 = 2 %)">{c => <Input {...c} required pattern="^(0(\.\d{1,6})?|1(\.0{1,6})?)$" value={rule.rate}
          onChange={e => setRule({ ...rule, rate: e.target.value.trim() })} />}</Field>
        <Field label="Valid from">{c => <Input {...c} type="date" required value={rule.valid_from} onChange={e => setRule({ ...rule, valid_from: e.target.value })} />}</Field>
        <div><Button type="submit" variant="secondary" disabled={busy || !entity} icon={<Plus size={16} aria-hidden="true" />}>Add rule</Button></div>
      </form>}
    </Panel>
  </div>;
}
