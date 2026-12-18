import { useState } from 'react';
import { Badge, Button, Input, MoneyText, Text, type BadgeTone } from '../../../components/atoms';
import { Notice, Panel, StatCard } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { AMOUNT_PATTERN } from '../../../services/costs';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { useApiGet } from '../../../hooks/useApiGet';
import { percent } from '../../../utils/format';
import type { Claim, ClaimList, ClaimsProps } from './Claims.Types';

/* Claim tracker (WP-16, SCR-073): claimed vs realized credits per claim. Claims are manual
   records; credits are entered here from the counterparty's statement. */
const TYPE_LABELS: Record<string, string> = { lost: 'Lost', damaged: 'Damaged', refund_without_return: 'Refund without return',
  return_not_received: 'Return not received', fee_overcharge_weight: 'Weight overcharge', fee_overcharge_dimension: 'Dimension overcharge' };
const STATUS: Record<string, [string, BadgeTone]> = {
  filed: ['Filed', 'info'], appealed: ['Appealed', 'info'], partial: ['Partly realized', 'warning'],
  realized: ['Realized', 'success'], rejected: ['Rejected', 'danger'], withdrawn: ['Withdrawn', 'neutral'],
};
const status = (s: string): [string, BadgeTone] => STATUS[s] ?? [s, 'neutral'];

export function Claims({ workspace, preview, onSessionExpired, csrf, readOnly }: ClaimsProps) {
  const list = useApiGet<ClaimList>(preview || !workspace ? null : '/moneyback/claims', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, list.retry);
  const [credit, setCredit] = useState<Record<string, { amount: string; day: string }>>({});
  if (preview) return <Panel title="Claims"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load exceptions" /></Panel>;
  const data = list.data;
  const patch = (c: Claim, next: string) => void run(() => send('PATCH', `/moneyback/claims/${c.id}`, workspace, csrf, { revision: c.revision, status: next }));
  const nameOf = (c: Claim) => c.case_reference ?? c.reference ?? c.order_external_id ?? c.id;
  const columns: DataColumn<Claim>[] = [
    { key: 'claim', header: 'Claim', rowHeader: true, cell: c => <>{TYPE_LABELS[c.candidate_type] ?? c.candidate_type} · {nameOf(c)}
      <Text block tone="muted" size="xs">Filed {c.filed_on} · {c.age_days} days · deadline {c.deadline ?? '—'}</Text>
      {c.policy_version && <Text block size="xs">{c.policy_version}</Text>}</> },
    { key: 'counterparty', header: 'Counterparty', cell: c => <Text size="xs">{c.counterparty}</Text> },
    { key: 'claimed', header: 'Claimed', align: 'right', cell: c => <MoneyText value={c.claimed_amount} /> },
    { key: 'realized', header: 'Realized', align: 'right', cell: c => <><MoneyText value={c.realized} />
      <Text block tone="muted" size="xs">{percent(c.realization_rate)} · open <MoneyText value={c.open} /></Text>
      {c.reimbursement_gap && c.reimbursement_gap.amount !== '0.0000' && <Text block size="xs">Gap to cost <MoneyText value={c.reimbursement_gap} /></Text>}</> },
    { key: 'status', header: 'Status', cell: c => <Badge tone={status(c.status)[1]} label={status(c.status)[0]} /> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: c => {
      if (readOnly || ['realized', 'withdrawn'].includes(c.status)) return null;
      const draft = credit[c.id] ?? { amount: '', day: '' };
      const name = nameOf(c);
      return <div className="flex flex-wrap items-center gap-2">
        <div className="w-28"><Input aria-label={`Credit amount for ${name}`} placeholder="Amount" inputMode="decimal" pattern={AMOUNT_PATTERN}
          value={draft.amount} onChange={e => setCredit({ ...credit, [c.id]: { ...draft, amount: e.target.value.trim() } })} /></div>
        <div className="w-40"><Input aria-label={`Credit date for ${name}`} type="date" value={draft.day}
          onChange={e => setCredit({ ...credit, [c.id]: { ...draft, day: e.target.value } })} /></div>
        <Button variant="secondary" disabled={busy || !draft.amount || !draft.day} aria-label={`Record credit for ${name}`}
          onClick={() => void run(() => send('POST', `/moneyback/claims/${c.id}/credits`, workspace, csrf,
            { revision: c.revision, amount: draft.amount, received_on: draft.day })).then(ok => { if (ok) setCredit({ ...credit, [c.id]: { amount: '', day: '' } }); })}>
          Record credit</Button>
        {c.status === 'rejected'
          ? <Button variant="ghost" disabled={busy} aria-label={`Appeal ${name}`} onClick={() => patch(c, 'appealed')}>Appeal</Button>
          : <Button variant="ghost" disabled={busy} aria-label={`Mark rejected: ${name}`} onClick={() => patch(c, 'rejected')}>Mark rejected</Button>}
      </div>;
    } },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change alerts or claims</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {data && data.totals.length > 0 && <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Claim totals">
      {data.totals.map(t => <StatCard key={t.claimed.currency} label={`Realized · ${t.claimed.currency}`} value={<MoneyText value={t.realized} />}
        detail={<>of <MoneyText value={t.claimed} /> claimed · {percent(t.rate)}</>} />)}
    </section>}
    <Panel title="Claims" flush>
      <DataTable caption="Claims and realized credits" columns={columns} rows={data?.items ?? []} rowKey={c => c.id}
        loading={list.loading && !data} empty={{ title: 'No claims yet', detail: 'File claims from the Money Back candidate lists' }} />
    </Panel>
  </div>;
}
