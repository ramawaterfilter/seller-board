import { useEffect, useRef, useState, type FormEvent } from 'react';
import { RefreshCw, TriangleAlert } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { When } from '../../components/ui/When';
import { AMOUNT_PATTERN, send } from '../../costsApi';
import { profitPath, useApiGet, type MoneyValue } from '../../profitApi';
import { useReportFilter } from '../../shell/filters';
import { MoneyText } from '../../components/atoms/Money';
import { percent } from '../../utils/format';

/* Exceptions (WP-17) and Money Back (WP-16): alerts dashboard (SCR-076), alert routing
   (SCR-077), candidates (SCR-070 lost & damaged, SCR-071 refunds without return, SCR-072
   fee changes) and the claim tracker (SCR-073). Claims are manual records: nothing is sent
   to a 3PL, courier or marketplace from here. */
interface Props { workspace: string; preview: boolean; onSessionExpired: () => void; csrf: string; readOnly: boolean }
interface Alert { id: string; rule_type: string; label: string; category: string; priority: 'major' | 'minor';
  description: string; comment: string | null; raised_at: string; resolved_at: string | null; revision: number;
  store: string | null; sku: string | null; escalated: boolean; delivered: Record<string, string> }
interface Rule { rule_type: string; label: string; category: string; priority: 'major' | 'minor'; params: Record<string, string | number>;
  dedup_ttl_hours: number; escalate_after_hours: number; channels: string[]; recipients: string[]; enabled: boolean; revision: number | null }
interface Candidate { id: string; candidate_type: string; counterparty: string | null; claimable: boolean; sku: string | null;
  title: string | null; order_external_id: string | null; reference: string | null; event_day: string;
  eligibility_deadline: string | null; days_left: number | null; qty: number | null; unit_cost: MoneyValue | null;
  estimated_amount: MoneyValue | null; status: string; revision: number; store: string | null; warehouse: string | null }
interface Claim { id: string; candidate_type: string; counterparty: string | null; sku: string | null; reference: string | null;
  order_external_id: string | null; case_reference: string | null; policy_version: string | null; deadline: string | null;
  filed_on: string; status: string; revision: number; claimed_amount: MoneyValue; realized: MoneyValue; open: MoneyValue;
  realization_rate: string | null; reimbursement_gap: MoneyValue | null; age_days: number;
  credits: { id: string; amount: MoneyValue; received_on: string; reference: string | null }[] }

const TYPE_LABELS: Record<string, string> = { lost: 'Lost', damaged: 'Damaged', refund_without_return: 'Refund without return',
  return_not_received: 'Return not received', fee_overcharge_weight: 'Weight overcharge', fee_overcharge_dimension: 'Dimension overcharge' };
const CATEGORY_LABELS: Record<string, string> = { inventory: 'Inventory', financial: 'Financial', advertising: 'Ad spend',
  system: 'Data sources', product: 'Product', performance: 'Performance' };
const GROUPS = { 'lost-damaged': ['Lost & damaged', 'Losses and damaged units in your warehouses over the last 60 days, valued at unit cost. Your own factory losses are internal write-offs.'],
  returns: ['Refunds without return', 'Refunds whose item has not come back 45 days later; claimable up to 105 days.'],
  'fee-changes': ['Fee changes', 'Courier lines billed above 1.1 × the declared weight (needs courier invoices). Amazon FBA fee changes need the Amazon connector.'] } as const;

function useWriter(onSessionExpired: () => void, refresh: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); refresh(); return true; }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) refresh();
      return false;
    } finally { setBusy(false); }
  }
  return { busy, error, run };
}

function Preview() {
  return <section className="panel"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to load exceptions." /></section>;
}

function ReadOnly({ on }: { on: boolean }) {
  return on ? <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
    Read only: this workspace is a demo or your role cannot change alerts or claims.</div> : null;
}

export function Alerts({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const { filter } = useReportFilter();
  const [status, setStatus] = useState<'open' | 'resolved' | 'all'>('open');
  const [priority, setPriority] = useState('');
  const list = useApiGet<{ items: Alert[]; open_by_category: Record<string, { major: number; minor: number }>; timezone: string }>(
    preview || !workspace ? null : `/alerts?status=${status}&priority=${priority}`, workspace, onSessionExpired);
  const { busy, error, run } = useWriter(onSessionExpired, list.retry);
  const [result, setResult] = useState<{ raised: number; cleared: number } | null>(null);
  const ran = useRef(false);
  const check = () => void run(async () => setResult(await send('POST',
    profitPath('run', filter).replace('/profit/', '/alerts/'), workspace, csrf)));
  useEffect(() => { if (!preview && workspace && !readOnly && !ran.current) { ran.current = true; check(); } });
  if (preview) return <Preview />;
  const data = list.data;
  const tz = data?.timezone ?? 'UTC';
  return <>
    <ReadOnly on={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {data && <section className="kpi-grid" aria-label="Open alerts by category">
      {Object.entries(CATEGORY_LABELS).filter(([k]) => data.open_by_category[k]).map(([k, label]) =>
        <div className="kpi-card" key={k}><span className="kpi-label">{label}</span>
          <strong>{data.open_by_category[k].major + data.open_by_category[k].minor}</strong>
          <span className="tiny muted">{data.open_by_category[k].major} major · {data.open_by_category[k].minor} minor</span></div>)}
    </section>}
    <section className="panel data-table" aria-label="Alerts">
      <div className="table-toolbar">
        <label className="topbar-field"><span>Status</span><select value={status} onChange={e => setStatus(e.target.value as typeof status)}>
          <option value="open">Open</option><option value="resolved">Resolved</option><option value="all">All</option></select></label>
        <label className="topbar-field"><span>Priority</span><select value={priority} onChange={e => setPriority(e.target.value)}>
          <option value="">All</option><option value="major">Major</option><option value="minor">Minor</option></select></label>
        {!readOnly && <>
          <button type="button" className="secondary-button" disabled={busy} onClick={check}><RefreshCw size={15} aria-hidden="true" />Run checks</button>
          <button type="button" className="secondary-button" disabled={busy || !data?.items.some(a => !a.resolved_at)}
            onClick={() => void run(() => send('POST', '/alerts/resolve-all', workspace, csrf, {}))}>Resolve all</button></>}
        {result && <span className="tiny muted" role="status">{result.raised} new · {result.cleared} cleared</span>}
      </div>
      <div className="table-scroll"><table><caption className="sr-only">Alerts</caption>
        <thead><tr><th scope="col">Alert</th><th scope="col">Priority</th><th scope="col">Raised</th><th scope="col">Delivery</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(data?.items ?? []).map(a => <tr key={a.id}>
          <th scope="row">{a.description}<span className="tiny muted block">{a.label} · {CATEGORY_LABELS[a.category] ?? a.category}</span>
            {a.comment && <span className="tiny block">{a.comment}</span>}</th>
          <td><StatusBadge tone={a.priority === 'major' ? 'danger' : 'warning'} label={a.priority === 'major' ? 'Major' : 'Minor'} />
            {a.escalated && <span className="tiny block">Escalated</span>}</td>
          <td className="tiny"><When value={a.raised_at} tz={tz} />{a.resolved_at && <span className="block">Resolved <When value={a.resolved_at} tz={tz} /></span>}</td>
          <td className="tiny">{Object.entries(a.delivered).map(([k, v]) => <span key={k} className="block">
            {k === 'in_app' ? 'In-app' : 'E-mail'}{v === 'not_configured' ? ': not configured' : ''}</span>)}</td>
          <td>{!readOnly && !a.resolved_at && <button type="button" className="secondary-button" disabled={busy}
            aria-label={`Resolve: ${a.description}`}
            onClick={() => void run(() => send('POST', `/alerts/${a.id}/resolve`, workspace, csrf, { revision: a.revision }))}>Resolve</button>}</td>
        </tr>)}
          {!list.loading && !data?.items.length && <tr><td colSpan={5}><EmptyState title="No alerts"
            detail={status === 'open' ? 'Nothing needs attention right now.' : 'No alerts match these filters.'} /></td></tr>}
        </tbody></table></div>
      <div className="table-footer"><span>Repeat findings are suppressed within each rule's dedup window; alerts clear themselves when
        the condition goes away. Ad alerts cover spend only.</span></div>
    </section>
  </>;
}

export function AlertRouting({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const list = useApiGet<{ items: Rule[]; users: { id: string; display_name: string }[]; email_configured: boolean }>(
    preview || !workspace ? null : '/alert-rules', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(onSessionExpired, list.retry);
  if (preview) return <Preview />;
  const data = list.data;
  const patch = (r: Rule, body: Record<string, unknown>) => void run(() =>
    send('PATCH', `/alert-rules/${r.rule_type}`, workspace, csrf, { revision: r.revision, ...body }));
  return <>
    <ReadOnly on={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {data && !data.email_configured && <p className="tiny muted" role="status">E-mail delivery is not configured: e-mail routing is saved
      and shown as “not configured” on each alert until a sender is set up.</p>}
    <section className="panel data-table" aria-label="Alert rules">
      <div className="table-scroll"><table><caption className="sr-only">Alert rules and routing</caption>
        <thead><tr><th scope="col">Rule</th><th scope="col">On</th><th scope="col">Priority</th><th scope="col">Dedup window</th>
          <th scope="col">E-mail</th><th scope="col">Recipients</th></tr></thead>
        <tbody>{(data?.items ?? []).map(r => <tr key={r.rule_type}>
          <th scope="row">{r.label}<span className="tiny muted block">{r.rule_type} · {CATEGORY_LABELS[r.category]}</span>
            {Object.keys(r.params).length > 0 && <span className="tiny block">{Object.entries(r.params).map(([k, v]) => `${k.replace('_', ' ')} ${v}`).join(' · ')}</span>}</th>
          <td><input type="checkbox" aria-label={`Enable ${r.label}`} checked={r.enabled} disabled={readOnly || busy}
            onChange={e => patch(r, { enabled: e.target.checked })} /></td>
          <td><select aria-label={`Priority for ${r.label}`} value={r.priority} disabled={readOnly || busy}
            onChange={e => patch(r, { priority: e.target.value })}><option value="major">Major</option><option value="minor">Minor</option></select></td>
          <td>{r.dedup_ttl_hours} h<span className="tiny muted block">escalate after {r.escalate_after_hours} h</span></td>
          <td><input type="checkbox" aria-label={`E-mail for ${r.label}`} checked={r.channels.includes('email')} disabled={readOnly || busy}
            onChange={e => patch(r, { channels: e.target.checked ? ['in_app', 'email'] : ['in_app'] })} /></td>
          <td><select aria-label={`Recipients for ${r.label}`} multiple value={r.recipients} disabled={readOnly || busy}
            onChange={e => patch(r, { recipients: [...e.target.selectedOptions].map(o => o.value) })}>
            {(data?.users ?? []).map(u => <option key={u.id} value={u.id}>{u.display_name}</option>)}</select></td>
        </tr>)}</tbody></table></div>
    </section>
  </>;
}

export function MoneyBack({ workspace, preview, onSessionExpired, csrf, readOnly, group }: Props & { group: keyof typeof GROUPS }) {
  const list = useApiGet<{ as_of: string; items: Candidate[]; claimable_totals: MoneyValue[] }>(
    preview || !workspace ? null : `/moneyback/candidates?group=${group}`, workspace, onSessionExpired);
  const { filter } = useReportFilter();
  const { busy, error, run } = useWriter(onSessionExpired, list.retry);
  const [claiming, setClaiming] = useState<Candidate | null>(null);
  const [form, setForm] = useState({ amount: '', case_reference: '', policy_version: '', evidence_note: '' });
  if (preview) return <Preview />;
  const [title, detail] = GROUPS[group];
  function file(e: FormEvent) {
    e.preventDefault();
    if (!claiming) return;
    void run(() => send('POST', `/moneyback/candidates/${claiming.id}/claims`, workspace, csrf, {
      revision: claiming.revision, claimed_amount: form.amount, case_reference: form.case_reference || null,
      policy_version: form.policy_version || null, evidence_note: form.evidence_note || null }))
      .then(ok => { if (ok) setClaiming(null); });
  }
  const items = list.data?.items ?? [];
  return <>
    <ReadOnly on={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    <section className="panel data-table" aria-label={title}>
      <div className="table-toolbar"><h2 className="panel-title">{title}</h2>
        {!readOnly && <button type="button" className="secondary-button" disabled={busy}
          onClick={() => void run(() => send('POST', profitPath('scan', filter).replace('/profit/', '/moneyback/'), workspace, csrf))}>
          <RefreshCw size={15} aria-hidden="true" />Scan now</button>}
        {list.data && list.data.claimable_totals.length > 0 && <span className="tiny">Claimable: {list.data.claimable_totals.map((t, i) =>
          <MoneyText key={i} value={t} />)}</span>}</div>
      <p className="tiny muted">{detail}</p>
      {claiming && <form className="batch-form" onSubmit={file} aria-label={`File claim for ${claiming.reference ?? claiming.order_external_id ?? claiming.sku}`}>
        <label className="topbar-field"><span>Claimed amount ({claiming.estimated_amount?.currency})</span>
          <input required inputMode="decimal" pattern={AMOUNT_PATTERN} value={form.amount} onChange={e => setForm({ ...form, amount: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Case reference</span><input maxLength={120} value={form.case_reference}
          onChange={e => setForm({ ...form, case_reference: e.target.value })} /></label>
        <label className="topbar-field"><span>Policy version</span><input maxLength={120} value={form.policy_version}
          onChange={e => setForm({ ...form, policy_version: e.target.value })} /></label>
        <label className="topbar-field wide-field"><span>Evidence note</span><input maxLength={1000} value={form.evidence_note}
          onChange={e => setForm({ ...form, evidence_note: e.target.value })} /></label>
        <button type="submit" className="primary-button" disabled={busy}>File claim</button>
        <button type="button" className="secondary-button" onClick={() => setClaiming(null)}>Cancel</button>
      </form>}
      <div className="table-scroll"><table><caption className="sr-only">{title} candidates</caption>
        <thead><tr><th scope="col">Candidate</th><th scope="col">Where</th><th scope="col" className="numeric">Units</th>
          <th scope="col" className="numeric">Estimate</th><th scope="col">Deadline</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{items.map(c => { const name = c.reference ?? c.order_external_id ?? c.sku ?? c.id; return <tr key={c.id}>
          <th scope="row">{TYPE_LABELS[c.candidate_type] ?? c.candidate_type} · {name}
            <span className="tiny muted block">{c.title ?? ''}{c.order_external_id && c.sku ? ` · ${c.sku}` : ''}</span></th>
          <td className="tiny">{c.warehouse ?? c.store}<span className="block">{c.counterparty}</span>
            {!c.claimable && <span className="block">Internal write-off</span>}</td>
          <td className="numeric">{c.qty ?? '—'}</td>
          <td className="numeric"><MoneyText value={c.estimated_amount} /></td>
          <td className="tiny">{c.eligibility_deadline ?? '—'}{c.days_left !== null && <span className="block">{c.days_left} days left</span>}</td>
          <td>{!readOnly && <span className="inline-actions">
            {c.claimable && c.estimated_amount && <button type="button" className="secondary-button" aria-label={`Claim ${name}`}
              onClick={() => { setClaiming(c); setForm({ amount: c.estimated_amount!.amount, case_reference: '', policy_version: '', evidence_note: '' }); }}>Claim</button>}
            <button type="button" className="secondary-button" disabled={busy} aria-label={`Ignore ${name}`}
              onClick={() => void run(() => send('PATCH', `/moneyback/candidates/${c.id}`, workspace, csrf, { revision: c.revision, status: 'ignored' }))}>Ignore</button>
          </span>}</td></tr>; })}
          {!list.loading && !items.length && <tr><td colSpan={6}><EmptyState title="No open candidates" detail="Run a scan after new stock counts or refunds arrive." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}

export function Claims({ workspace, preview, onSessionExpired, csrf, readOnly }: Props) {
  const list = useApiGet<{ items: Claim[]; totals: { claimed: MoneyValue; realized: MoneyValue; rate: string | null }[] }>(
    preview || !workspace ? null : '/moneyback/claims', workspace, onSessionExpired);
  const { busy, error, run } = useWriter(onSessionExpired, list.retry);
  const [credit, setCredit] = useState<Record<string, { amount: string; day: string }>>({});
  if (preview) return <Preview />;
  const data = list.data;
  const patch = (c: Claim, status: string) => void run(() => send('PATCH', `/moneyback/claims/${c.id}`, workspace, csrf, { revision: c.revision, status }));
  return <>
    <ReadOnly on={readOnly} />
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {data && data.totals.length > 0 && <section className="kpi-grid" aria-label="Claim totals">
      {data.totals.map(t => <div key={t.claimed.currency} className="kpi-card"><span className="kpi-label">Realized · {t.claimed.currency}</span>
        <strong><MoneyText value={t.realized} /></strong><span className="tiny muted">of <MoneyText value={t.claimed} /> claimed · {percent(t.rate)}</span></div>)}
    </section>}
    <section className="panel data-table" aria-label="Claims">
      <div className="table-scroll"><table><caption className="sr-only">Claims and realized credits</caption>
        <thead><tr><th scope="col">Claim</th><th scope="col">Counterparty</th><th scope="col" className="numeric">Claimed</th>
          <th scope="col" className="numeric">Realized</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(data?.items ?? []).map(c => { const draft = credit[c.id] ?? { amount: '', day: '' }; const name = c.case_reference ?? c.reference ?? c.order_external_id ?? c.id;
          return <tr key={c.id}>
            <th scope="row">{TYPE_LABELS[c.candidate_type] ?? c.candidate_type} · {name}
              <span className="tiny muted block">filed {c.filed_on} · {c.age_days} days · deadline {c.deadline ?? '—'}</span>
              {c.policy_version && <span className="tiny block">{c.policy_version}</span>}</th>
            <td className="tiny">{c.counterparty}</td>
            <td className="numeric"><MoneyText value={c.claimed_amount} /></td>
            <td className="numeric"><MoneyText value={c.realized} /><span className="tiny muted block">{percent(c.realization_rate)} · open <MoneyText value={c.open} /></span>
              {c.reimbursement_gap && c.reimbursement_gap.amount !== '0.0000' && <span className="tiny block">Gap to cost <MoneyText value={c.reimbursement_gap} /></span>}</td>
            <td>{c.status}</td>
            <td>{!readOnly && !['realized', 'withdrawn'].includes(c.status) && <span className="inline-actions">
              <input aria-label={`Credit amount for ${name}`} className="inline-qty" inputMode="decimal" pattern={AMOUNT_PATTERN}
                value={draft.amount} onChange={e => setCredit({ ...credit, [c.id]: { ...draft, amount: e.target.value.trim() } })} />
              <input aria-label={`Credit date for ${name}`} type="date" value={draft.day}
                onChange={e => setCredit({ ...credit, [c.id]: { ...draft, day: e.target.value } })} />
              <button type="button" className="secondary-button" disabled={busy || !draft.amount || !draft.day} aria-label={`Record credit for ${name}`}
                onClick={() => void run(() => send('POST', `/moneyback/claims/${c.id}/credits`, workspace, csrf,
                  { revision: c.revision, amount: draft.amount, received_on: draft.day })).then(ok => { if (ok) setCredit({ ...credit, [c.id]: { amount: '', day: '' } }); })}>
                Record credit</button>
              {c.status === 'rejected' ? <button type="button" className="secondary-button" disabled={busy} aria-label={`Appeal ${name}`} onClick={() => patch(c, 'appealed')}>Appeal</button>
                : <button type="button" className="secondary-button" disabled={busy} aria-label={`Mark ${name} rejected`} onClick={() => patch(c, 'rejected')}>Rejected</button>}
            </span>}</td></tr>; })}
          {!list.loading && !data?.items.length && <tr><td colSpan={6}><EmptyState title="No claims yet" detail="File claims from the Money Back candidate lists." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}
