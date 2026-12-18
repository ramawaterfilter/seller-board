import { useState, type FormEvent } from 'react';
import { RefreshCw } from 'lucide-react';
import { Button, Input, MoneyText, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { AMOUNT_PATTERN } from '../../../services/costs';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import type { Candidate, CandidateList, MoneyBackGroup, MoneyBackProps } from './MoneyBack.Types';

/* Money Back candidates (WP-16): lost & damaged (SCR-070), refunds without return (SCR-071) and
   fee changes (SCR-072). Claims are manual records: nothing is sent to a 3PL, courier or
   marketplace from here. */
const TYPE_LABELS: Record<string, string> = { lost: 'Lost', damaged: 'Damaged', refund_without_return: 'Refund without return',
  return_not_received: 'Return not received', fee_overcharge_weight: 'Weight overcharge', fee_overcharge_dimension: 'Dimension overcharge' };
const GROUPS: Record<MoneyBackGroup, [string, string]> = {
  'lost-damaged': ['Lost & damaged', 'Losses and damaged units in your warehouses over the last 60 days, valued at unit cost. Your own factory losses are internal write-offs.'],
  returns: ['Refunds without return', 'Refunds whose item has not come back 45 days later; claimable up to 105 days.'],
  'fee-changes': ['Fee changes', 'Courier lines billed above 1.1 × the declared weight (needs courier invoices). Amazon FBA fee changes need the Amazon connector.'],
};
const nameOf = (c: Candidate) => c.reference ?? c.order_external_id ?? c.sku ?? c.id;

export function MoneyBack({ workspace, preview, onSessionExpired, csrf, readOnly, group }: MoneyBackProps) {
  const list = useApiGet<CandidateList>(preview || !workspace ? null : `/moneyback/candidates?group=${group}`, workspace, onSessionExpired);
  const { filter } = useReportFilter();
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const [claiming, setClaiming] = useState<Candidate | null>(null);
  const [form, setForm] = useState({ amount: '', case_reference: '', policy_version: '', evidence_note: '' });
  const [title, detail] = GROUPS[group];
  if (preview) return <Panel title={title}><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load exceptions" /></Panel>;
  function file(e: FormEvent) {
    e.preventDefault();
    if (!claiming) return;
    void run(() => send('POST', `/moneyback/candidates/${claiming.id}/claims`, workspace, csrf, {
      revision: claiming.revision, claimed_amount: form.amount, case_reference: form.case_reference || null,
      policy_version: form.policy_version || null, evidence_note: form.evidence_note || null }))
      .then(ok => { if (ok) setClaiming(null); });
  }
  const totals = list.data?.claimable_totals ?? [];
  const columns: DataColumn<Candidate>[] = [
    { key: 'candidate', header: 'Candidate', rowHeader: true, cell: c => <>{TYPE_LABELS[c.candidate_type] ?? c.candidate_type} · {nameOf(c)}
      <Text block tone="muted" size="xs">{c.title ?? ''}{c.order_external_id && c.sku ? ` · ${c.sku}` : ''}</Text></> },
    { key: 'where', header: 'Where', cell: c => <Text size="xs">{c.warehouse ?? c.store}<Text block size="xs">{c.counterparty}</Text>
      {!c.claimable && <Text block size="xs">Internal write-off</Text>}</Text> },
    { key: 'units', header: 'Units', align: 'right', cell: c => c.qty ?? '—' },
    { key: 'estimate', header: 'Estimate', align: 'right', cell: c => <MoneyText value={c.estimated_amount} /> },
    { key: 'deadline', header: 'Deadline', cell: c => <Text size="xs">{c.eligibility_deadline ?? '—'}
      {c.days_left !== null && <Text block size="xs">{c.days_left} days left</Text>}</Text> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: c => !readOnly && <div className="flex flex-wrap gap-2">
      {c.claimable && c.estimated_amount && <Button variant="secondary" aria-label={`Claim ${nameOf(c)}`}
        onClick={() => { setClaiming(c); setForm({ amount: c.estimated_amount!.amount, case_reference: '', policy_version: '', evidence_note: '' }); }}>Claim</Button>}
      <Button variant="ghost" disabled={busy} aria-label={`Ignore ${nameOf(c)}`}
        onClick={() => void run(() => send('PATCH', `/moneyback/candidates/${c.id}`, workspace, csrf, { revision: c.revision, status: 'ignored' }))}>Ignore</Button>
    </div> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change alerts or claims</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    <Panel title={title} description={detail} flush
      actions={<>
        {totals.length > 0 && <Text>Claimable: {totals.map((t, i) => <span key={t.currency}>{i > 0 && ' · '}<MoneyText value={t} /></span>)}</Text>}
        {!readOnly && <Button variant="secondary" disabled={busy} icon={<RefreshCw size={16} aria-hidden="true" />}
          onClick={() => void run(() => send('POST', profitPath('scan', filter).replace('/profit/', '/moneyback/'), workspace, csrf))}>
          Scan now</Button>}
      </>}>
      {claiming && <form aria-label={`File claim for ${nameOf(claiming)}`} onSubmit={file}
        className="grid items-end gap-4 px-4 pb-4 sm:grid-cols-2 sm:px-5 lg:grid-cols-4">
        <Text weight="medium" className="sm:col-span-2 lg:col-span-4">File claim · {TYPE_LABELS[claiming.candidate_type] ?? claiming.candidate_type} · {nameOf(claiming)}</Text>
        <Field label={`Claimed amount (${claiming.estimated_amount?.currency})`}>{c => <Input {...c} required inputMode="decimal"
          pattern={AMOUNT_PATTERN} value={form.amount} onChange={e => setForm({ ...form, amount: e.target.value.trim() })} />}</Field>
        <Field label="Case reference">{c => <Input {...c} maxLength={120} value={form.case_reference}
          onChange={e => setForm({ ...form, case_reference: e.target.value })} />}</Field>
        <Field label="Policy version">{c => <Input {...c} maxLength={120} value={form.policy_version}
          onChange={e => setForm({ ...form, policy_version: e.target.value })} />}</Field>
        <Field label="Evidence note">{c => <Input {...c} maxLength={1000} value={form.evidence_note}
          onChange={e => setForm({ ...form, evidence_note: e.target.value })} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={busy}>File claim</Button>
          <Button variant="ghost" onClick={() => setClaiming(null)}>Cancel</Button>
        </div>
      </form>}
      <DataTable caption={`${title} candidates`} columns={columns} rows={list.data?.items ?? []} rowKey={c => c.id}
        loading={list.loading && !list.data} empty={{ title: 'No open candidates', detail: 'Run a scan after new stock counts or refunds arrive' }} />
    </Panel>
  </div>;
}
