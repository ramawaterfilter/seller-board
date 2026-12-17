import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Button, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { ConfirmDelete, Field, Notice, Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { useRunner } from '../../../hooks/useRunner';
import { useFormCurrency } from '../../../hooks/useWorkspaceDirectory';
import type { CashEntry, CashflowData, CashflowProps, CashRow } from './Cashflow.Types';

/* Cashflow (SCR-112, CALC-073, WP-25). Every figure is a 4-dp string from the API; unknown renders
   as a dash, never 0. */
const ENTRY_KINDS: [string, string][] = [['opening', 'Opening balance'], ['investment', 'Investment'], ['loan', 'Loan received'],
  ['dividend', 'Dividend / drawings'], ['other_in', 'Other money in'], ['other_out', 'Other money out']];
const MONEY_COLS: [Exclude<keyof CashRow, 'month' | 'complete'>, string][] = [['opening', 'Opening'], ['payouts', 'Payouts (est.)'],
  ['investments', 'Money in'], ['expenses', 'Operating out'], ['goods', 'Purchase orders'], ['dividends', 'Money out'], ['net', 'Net'], ['closing', 'Closing']];
const MONTHS: DataColumn<CashRow>[] = [
  { key: 'month', header: 'Month', rowHeader: true, cell: r => <>{r.month}{!r.complete && <Text block tone="muted" size="xs">in progress</Text>}</> },
  ...MONEY_COLS.map(([k, label]): DataColumn<CashRow> => ({ key: k, header: label, align: 'right',
    cell: r => (k === 'closing' ? <Text weight="medium"><MoneyText value={r[k]} /></Text> : <MoneyText value={r[k]} />) })),
];

export function Cashflow({ workspace, preview, onSessionExpired, csrf, readOnly }: CashflowProps) {
  const { filter } = useReportFilter();
  const body = useApiGet<CashflowData>(preview || !workspace ? null : profitPath('cashflow', filter).replace('/profit/', '/finance/'), workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, body.retry);
  const [draft, setDraft] = useState({ day: '', kind: 'opening', amount: '', currency: '', note: '' });
  const currency = useFormCurrency(draft.currency);
  if (preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to export reports." />;
  const data = body.data;
  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/finance/cashflow/entries', workspace, csrf, { ...draft, currency: currency.value, note: draft.note || null }))
      .then(ok => { if (ok) setDraft({ ...draft, amount: '', note: '' }); });
  }
  const entryColumns: DataColumn<CashEntry>[] = [
    { key: 'day', header: 'Date', rowHeader: true, cell: e => e.day },
    { key: 'kind', header: 'Type', cell: e => ENTRY_KINDS.find(([k]) => k === e.kind)?.[1] },
    { key: 'amount', header: 'Amount', align: 'right', cell: e => <MoneyText value={e.amount} /> },
    { key: 'note', header: 'Note', cell: e => e.note ?? '' },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: e => !readOnly && <ConfirmDelete name={`entry of ${e.day}`} busy={busy}
      onConfirm={() => void run(() => send('DELETE', `/finance/cashflow/entries/${e.id}?revision=${e.revision}`, workspace, csrf))} /> },
  ];
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: downloads work; saving exports, schedules and finance settings needs the right role outside demo workspaces.</Notice>}
    {(error || body.error) && <ErrorState message={error || body.error!} retry={body.error ? body.retry : undefined} />}
    {data && <section className="grid gap-4 sm:grid-cols-3" aria-label="Cash forecast">
      <StatCard label="Closing cash" value={<MoneyText value={data.rows.at(-1)?.closing ?? null} />} />
      <StatCard label="Next month net · forecast" value={<MoneyText value={data.forecast_next_net} />} detail="Mean of the last 3 complete months" />
      <StatCard label="Next month closing · forecast" value={<MoneyText value={data.forecast_closing} />} />
    </section>}
    <Panel title="Cashflow" flush footer="Payouts are estimated from net sales and channel fees until Shopify payouts are imported. Purchase orders count in the month they were ordered.">
      {data?.fx_missing && <Notice tone="warning" className="mx-4 mb-4 sm:mx-5">Some amounts have no FX rate and are left out.</Notice>}
      <DataTable caption={`Monthly cashflow${data ? ` ${data.from} to ${data.to}` : ''}`} columns={MONTHS} rows={data?.rows ?? []} rowKey={r => r.month}
        loading={body.loading && !data} empty={{ title: 'No months in this period' }} />
    </Panel>
    {!readOnly && <Panel title="Add cash entry" onSubmit={submit}>
      <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Date">{f => <Input {...f} type="date" required value={draft.day} onChange={e => setDraft({ ...draft, day: e.target.value })} />}</Field>
        <Field label="Type">{f => <Select {...f} value={draft.kind} onChange={e => setDraft({ ...draft, kind: e.target.value })}>
          {ENTRY_KINDS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        <Field label="Amount">{f => <Input {...f} required inputMode="decimal" pattern="^\d{1,14}(\.\d{1,4})?$" value={draft.amount}
          onChange={e => setDraft({ ...draft, amount: e.target.value.trim() })} />}</Field>
        <Field label="Currency">{f => <Select {...f} required value={currency.value} onChange={e => setDraft({ ...draft, currency: e.target.value })}>
          {currency.options.map(cur => <option key={cur} value={cur}>{cur || 'Choose currency'}</option>)}</Select>}</Field>
        <Field label="Note">{f => <Input {...f} maxLength={200} value={draft.note} onChange={e => setDraft({ ...draft, note: e.target.value })} />}</Field>
        <div><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add</Button></div>
      </div>
    </Panel>}
    {data && data.entries.length > 0 && <Panel title="Cash entries" flush>
      <DataTable caption="Manual cash entries" columns={entryColumns} rows={data.entries} rowKey={e => e.id} />
    </Panel>}
  </div>;
}
