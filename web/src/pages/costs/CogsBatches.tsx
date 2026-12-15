import { useState, type FormEvent } from 'react';
import { Plus, TriangleAlert } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { AMOUNT_PATTERN, send, type Batch, type BatchList, type ProductItem } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { MoneyText } from '../profit/format';

/* COGS batch editor (SCR-021, CALC-005 period method). A batch's unit cost applies to sales
   on or after its start date until the next batch. Writes send the row revision; a stale
   revision returns 409 and the list reloads. Deletion is soft (history kept, audited). */
const CURRENCIES = ['INR', 'GBP', 'USD', 'EUR'];

interface Draft { receipt_date: string; unit_cost: string; currency: string; comment: string }
const EMPTY: Draft = { receipt_date: '', unit_cost: '', currency: 'INR', comment: '' };

export function CogsBatches({ variantId, workspace, csrf, preview, readOnly, onSessionExpired, onOpenBatches }: {
  variantId: string; workspace: string; csrf: string; preview: boolean; readOnly: boolean;
  onSessionExpired: () => void; onOpenBatches: (variantId: string) => void;
}) {
  const picking = variantId === 'all';
  const list = useApiGet<BatchList>(preview || picking || !workspace ? null : `/variants/${variantId}/cost-batches`,
    workspace, onSessionExpired);
  const products = useApiGet<{ items: ProductItem[] }>(preview || !picking || !workspace ? null : '/products',
    workspace, onSessionExpired);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [edit, setEdit] = useState<Draft>(EMPTY);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); list.retry(); setEditing(null); setConfirming(null); setDraft(EMPTY); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) list.retry();
    } finally { setBusy(false); }
  }
  function create(event: FormEvent) {
    event.preventDefault();
    void run(() => send('POST', `/variants/${variantId}/cost-batches`, workspace, csrf,
      { ...draft, comment: draft.comment || null }));
  }
  function save(batch: Batch) {
    void run(() => send('PATCH', `/cost-batches/${batch.id}`, workspace, csrf, {
      revision: batch.revision, receipt_date: edit.receipt_date, unit_cost: edit.unit_cost,
      currency: edit.currency, comment: edit.comment || null }));
  }
  function remove(batch: Batch) {
    void run(() => send('DELETE', `/cost-batches/${batch.id}?revision=${batch.revision}`, workspace, csrf));
  }

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to edit cost batches." /></section>;
  if (picking) return <section className="panel data-table" aria-label="Choose a product">
    <div className="table-toolbar"><h2 className="panel-title">Choose a product</h2></div>
    {products.error && <ErrorState message={products.error} retry={products.retry} />}
    <ul className="pick-list">{(products.data?.items ?? []).map(p => <li key={p.variant_id}>
      <button type="button" className="secondary-button" onClick={() => onOpenBatches(p.variant_id)}>
        {p.title} · {p.sku}</button></li>)}</ul>
  </section>;

  const fields = (value: Draft, set: (d: Draft) => void, prefix: string) => <>
    <label className="topbar-field"><span>Starts on</span><input type="date" required value={value.receipt_date}
      onChange={e => set({ ...value, receipt_date: e.target.value })} id={`${prefix}-date`} /></label>
    <label className="topbar-field"><span>Unit cost</span><input inputMode="decimal" required pattern={AMOUNT_PATTERN}
      title="Up to 4 decimal places, no sign" value={value.unit_cost}
      onChange={e => set({ ...value, unit_cost: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Currency</span><select value={value.currency}
      onChange={e => set({ ...value, currency: e.target.value })}>
      {CURRENCIES.map(c => <option key={c}>{c}</option>)}</select></label>
    <label className="topbar-field wide-field"><span>Comment</span><input maxLength={500} value={value.comment}
      onChange={e => set({ ...value, comment: e.target.value })} /></label>
  </>;

  return <>
    {list.data && <p className="scope-line"><strong>{list.data.variant.title}</strong> · {list.data.variant.sku} ·
      method: cost per period</p>}
    {readOnly && <div className="connection-notice" role="status"><TriangleAlert size={17} aria-hidden="true" />
      Read only: this workspace is a demo or your role cannot edit costs.</div>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={create} aria-label="Add cost batch">
      <h2 className="panel-title">Add cost batch</h2>{fields(draft, setDraft, 'new')}
      <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Add batch</button>
      <p className="tiny muted">Applies to profit for sales on or after the start date, until the next batch.</p>
    </form>}
    <section className="panel data-table" aria-label="Cost batches">
      <div className="table-scroll"><table>
        <caption className="sr-only">Cost batches, newest first</caption>
        <thead><tr><th scope="col">Starts on</th><th scope="col">Scope</th><th scope="col" className="numeric">Unit cost</th>
          <th scope="col">Comment</th><th scope="col">Source</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(batch => editing === batch.id
          ? <tr key={batch.id}><td colSpan={6}><div className="batch-form inline-form">{fields(edit, setEdit, batch.id)}
              <button type="button" className="primary-button" disabled={busy} onClick={() => save(batch)}>Save</button>
              <button type="button" className="secondary-button" onClick={() => setEditing(null)}>Cancel</button></div></td></tr>
          : <tr key={batch.id}><th scope="row">{batch.receipt_date}</th>
              <td>{batch.store_id ? 'One store' : 'All channels'}</td>
              <td className="numeric"><MoneyText value={batch.unit_cost} /></td>
              <td className="tiny">{batch.comment ?? '—'}</td><td className="tiny">{batch.source}</td>
              <td>{!readOnly && <span className="inline-actions">
                <button type="button" className="secondary-button" onClick={() => {
                  setEditing(batch.id); setEdit({ receipt_date: batch.receipt_date, unit_cost: batch.unit_cost.amount,
                    currency: batch.unit_cost.currency, comment: batch.comment ?? '' });
                }}>Edit</button>
                {confirming === batch.id
                  ? <button type="button" className="secondary-button danger-button" disabled={busy} onClick={() => remove(batch)}>
                      Confirm delete</button>
                  : <button type="button" className="secondary-button" onClick={() => setConfirming(batch.id)}>Delete</button>}
              </span>}</td></tr>)}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={6}><EmptyState title="No cost batches"
            detail="Sales of this product stay COGS-missing (null, never zero) until a batch covers them." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}
