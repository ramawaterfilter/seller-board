import { useState, type FormEvent } from 'react';
import Decimal from 'decimal.js';
import { Plus, TriangleAlert } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { AMOUNT_PATTERN, send } from '../../costsApi';
import { useApiGet, type MoneyValue } from '../../profitApi';
import { MoneyText, percent } from '../profit/format';

/* Indirect expenses (SCR-030, CALC-024) and variable expense rules (SCR-031, CALC-011 /
   CALC-091). Workspace-wide indirect expenses are allocated to stores by daily sales share;
   rules flagged "show under advertising" are part of the Advertising line (CALC-079).
   Rates are typed as percentages and sent as fractions (decimal.js, no floats). */
export interface Expense {
  id: string; store_id: string | null; kind: 'indirect' | 'variable'; name: string; category: string | null;
  amount: MoneyValue | null; frequency: string | null; calc_basis: string | null; rate: string | null;
  show_under_advertising: boolean; starts_on: string; ends_on: string | null; revision: number;
}
interface StoreRow { id: string; name: string; market: string; active: boolean }

const FREQUENCY_LABELS: Record<string, string> = {
  one_time: 'One-off', daily: 'Every day', weekly: 'Every week', monthly: 'Every month',
  monthly_amortized: 'Monthly, spread daily',
};
const BASIS_LABELS: Record<string, string> = {
  pct_of_sales: '% of sales', per_order: 'Per order', per_unit: 'Per unit', pct_ad_spend: '% of ad spend',
};
const CURRENCIES = ['INR', 'GBP', 'USD', 'EUR'];
interface Draft {
  name: string; category: string; store_id: string; amount: string; currency: string; frequency: string;
  calc_basis: string; rate_pct: string; show_under_advertising: boolean; starts_on: string; ends_on: string;
}
const EMPTY: Draft = { name: '', category: '', store_id: '', amount: '', currency: 'INR', frequency: 'monthly',
  calc_basis: 'pct_of_sales', rate_pct: '', show_under_advertising: false, starts_on: '', ends_on: '' };

function toBody(kind: Expense['kind'], d: Draft) {
  const pct = kind === 'variable' && d.calc_basis.startsWith('pct');
  return {
    name: d.name, category: d.category || null, store_id: d.store_id || null,
    starts_on: d.starts_on, ends_on: d.ends_on || null,
    amount: pct ? null : d.amount, currency: pct ? null : d.currency,
    ...(kind === 'indirect' ? { frequency: d.frequency }
      : { calc_basis: d.calc_basis, show_under_advertising: d.show_under_advertising,
          rate: pct ? new Decimal(d.rate_pct || '0').dividedBy(100).toString() : null }),
  };
}

function fromExpense(e: Expense): Draft {
  return { name: e.name, category: e.category ?? '', store_id: e.store_id ?? '', amount: e.amount?.amount ?? '',
    currency: e.amount?.currency ?? 'INR', frequency: e.frequency ?? 'monthly', calc_basis: e.calc_basis ?? 'pct_of_sales',
    rate_pct: e.rate ? new Decimal(e.rate).times(100).toString() : '', show_under_advertising: e.show_under_advertising,
    starts_on: e.starts_on, ends_on: e.ends_on ?? '' };
}

export function Expenses({ kind, workspace, csrf, preview, readOnly, onSessionExpired }: {
  kind: Expense['kind']; workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
}) {
  const list = useApiGet<{ items: Expense[] }>(preview || !workspace ? null : `/expenses?kind=${kind}`, workspace, onSessionExpired);
  const stores = useApiGet<{ stores: StoreRow[] }>(preview || !workspace ? null : '/stores', workspace, onSessionExpired);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [editing, setEditing] = useState<Expense | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const storeName = (id: string | null) => (id ? stores.data?.stores.find(s => s.id === id)?.name ?? 'One store'
    : 'All stores (allocated by sales)');
  const pct = kind === 'variable' && draft.calc_basis.startsWith('pct');

  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); list.retry(); setDraft(EMPTY); setEditing(null); setConfirming(null); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The expense could not be saved.');
      if (err instanceof ApiError && err.status === 409) list.retry();
    } finally { setBusy(false); }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    const body = toBody(kind, draft);
    void run(() => editing
      ? send('PATCH', `/expenses/${editing.id}`, workspace, csrf, { ...body, revision: editing.revision })
      : send('POST', '/expenses', workspace, csrf, { ...body, kind }));
  }

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage expenses." /></section>;
  const set = (patch: Partial<Draft>) => setDraft({ ...draft, ...patch });
  return <>
    {readOnly && <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
      Read only: this workspace is a demo or your role cannot edit costs.</div>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit}
      aria-label={editing ? `Edit ${editing.name}` : kind === 'indirect' ? 'Add indirect expense' : 'Add variable expense rule'}>
      <h2 className="panel-title">{editing ? `Edit ${editing.name}` : kind === 'indirect' ? 'Add indirect expense' : 'Add variable expense rule'}</h2>
      <label className="topbar-field wide-field"><span>Name</span><input required maxLength={120} value={draft.name}
        onChange={e => set({ name: e.target.value })} /></label>
      <label className="topbar-field"><span>Category</span><input maxLength={60} value={draft.category}
        onChange={e => set({ category: e.target.value })} /></label>
      <label className="topbar-field"><span>Applies to</span><select value={draft.store_id} onChange={e => set({ store_id: e.target.value })}>
        <option value="">All stores (allocated by sales)</option>
        {(stores.data?.stores ?? []).filter(s => s.active).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      {kind === 'indirect'
        ? <label className="topbar-field"><span>Frequency</span><select value={draft.frequency} onChange={e => set({ frequency: e.target.value })}>
            {Object.entries(FREQUENCY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        : <label className="topbar-field"><span>Basis</span><select value={draft.calc_basis} onChange={e => set({ calc_basis: e.target.value })}>
            {Object.entries(BASIS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>}
      {pct
        ? <label className="topbar-field"><span>Rate (%)</span><input required inputMode="decimal" pattern="^\d{1,3}(\.\d{1,4})?$"
            value={draft.rate_pct} onChange={e => set({ rate_pct: e.target.value.trim() })} /></label>
        : <>
          <label className="topbar-field"><span>Amount</span><input required inputMode="decimal" pattern={AMOUNT_PATTERN}
            value={draft.amount} onChange={e => set({ amount: e.target.value.trim() })} /></label>
          <label className="topbar-field"><span>Currency</span><select value={draft.currency} onChange={e => set({ currency: e.target.value })}>
            {CURRENCIES.map(c => <option key={c}>{c}</option>)}</select></label></>}
      <label className="topbar-field"><span>Starts on</span><input type="date" required value={draft.starts_on}
        onChange={e => set({ starts_on: e.target.value })} /></label>
      <label className="topbar-field"><span>Ends on (optional)</span><input type="date" value={draft.ends_on} min={draft.starts_on || undefined}
        onChange={e => set({ ends_on: e.target.value })} /></label>
      {kind === 'variable' && <label className="tiny inline-check"><input type="checkbox" checked={draft.show_under_advertising}
        onChange={e => set({ show_under_advertising: e.target.checked })} /> Show under advertising</label>}
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />{editing ? 'Save changes' : 'Add'}</button>
      {editing && <button type="button" className="secondary-button" onClick={() => { setEditing(null); setDraft(EMPTY); }}>Cancel</button>}
      <p className="tiny muted">{kind === 'indirect'
        ? 'Recognised on its schedule; “Monthly, spread daily” books amount ÷ days in month each day.'
        : 'Computed per store and day from sales, orders, units or ad spend; flagged rules count as advertising.'}</p>
    </form>}
    <section className="panel data-table" aria-label={kind === 'indirect' ? 'Indirect expenses' : 'Variable expense rules'}>
      <div className="table-scroll"><table>
        <caption className="sr-only">{kind === 'indirect' ? 'Indirect expenses' : 'Variable expense rules'}</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Applies to</th>
          <th scope="col" className="numeric">{kind === 'indirect' ? 'Amount' : 'Rate / amount'}</th>
          <th scope="col">{kind === 'indirect' ? 'Frequency' : 'Basis'}</th><th scope="col">Starts</th><th scope="col">Ends</th>
          <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(e => <tr key={e.id}>
          <th scope="row"><span className="row-title">{e.name}</span>{e.category && <span className="tiny muted block">{e.category}</span>}
            {e.show_under_advertising && <span className="tiny block">Shown under advertising</span>}</th>
          <td className="tiny">{storeName(e.store_id)}</td>
          <td className="numeric">{e.rate ? percent(e.rate, 2) : <MoneyText value={e.amount} />}</td>
          <td>{e.frequency ? FREQUENCY_LABELS[e.frequency] : BASIS_LABELS[e.calc_basis ?? ''] ?? e.calc_basis}</td>
          <td>{e.starts_on}</td><td>{e.ends_on ?? 'Open'}</td>
          <td>{!readOnly && <span className="inline-actions">
            <button type="button" className="secondary-button" onClick={() => { setEditing(e); setDraft(fromExpense(e)); }}>
              Edit<span className="sr-only"> {e.name}</span></button>
            {confirming === e.id
              ? <button type="button" className="secondary-button danger-button" disabled={busy}
                  onClick={() => void run(() => send('DELETE', `/expenses/${e.id}?revision=${e.revision}`, workspace, csrf))}>Confirm delete</button>
              : <button type="button" className="secondary-button" onClick={() => setConfirming(e.id)}>
                  Delete<span className="sr-only"> {e.name}</span></button>}</span>}</td></tr>)}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={7}><EmptyState
            title={kind === 'indirect' ? 'No indirect expenses' : 'No variable expense rules'}
            detail="Net profit only includes expenses recorded here." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}
