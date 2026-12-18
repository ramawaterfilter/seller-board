import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { ApiError } from '../../../services/http';
import { Button, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { ConfirmDelete, Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { AMOUNT_PATTERN, type Batch, type BatchList, type ProductItem } from '../../../services/costs';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useFormCurrency } from '../../../hooks/useWorkspaceDirectory';
import type { BatchDraft, CogsBatchesProps } from './CogsBatches.Types';

/* COGS batch editor (SCR-021, CALC-005 period method). A batch's unit cost applies to sales
   on or after its start date until the next batch. Writes send the row revision; a stale
   revision returns 409 and the list reloads. Deletion is soft (history kept, audited). */
const EMPTY: BatchDraft = { receipt_date: '', unit_cost: '', currency: '', comment: '' };
const SOURCE_LABELS: Record<string, string> = { manual: 'Entered', import: 'CSV import', feed: 'Feed', bundle: 'From components' };

// Batches apply to all channels, so the default is the workspace reporting currency.
function BatchFields({ value, onChange }: { value: BatchDraft; onChange: (d: BatchDraft) => void }) {
  const currency = useFormCurrency(value.currency);
  return <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
    <Field label="Starts on">{c => <Input {...c} type="date" required value={value.receipt_date}
      onChange={e => onChange({ ...value, receipt_date: e.target.value })} />}</Field>
    <Field label="Unit cost" hint="Up to 4 decimal places, no sign">{c => <Input {...c} inputMode="decimal" required
      pattern={AMOUNT_PATTERN} title="Up to 4 decimal places, no sign" value={value.unit_cost}
      onChange={e => onChange({ ...value, unit_cost: e.target.value.trim() })} />}</Field>
    <Field label="Currency">{c => <Select {...c} required value={currency.value}
      onChange={e => onChange({ ...value, currency: e.target.value })}>
      {currency.options.map(cur => <option key={cur} value={cur}>{cur || 'Choose currency'}</option>)}</Select>}</Field>
    <Field label="Comment">{c => <Input {...c} maxLength={500} value={value.comment}
      onChange={e => onChange({ ...value, comment: e.target.value })} />}</Field>
  </div>;
}

export function CogsBatches({ variantId, workspace, csrf, preview, readOnly, onSessionExpired, onOpenBatches }: CogsBatchesProps) {
  const picking = variantId === 'all';
  const list = useApiGet<BatchList>(preview || picking || !workspace ? null : `/variants/${variantId}/cost-batches`,
    workspace, onSessionExpired);
  const products = useApiGet<{ items: ProductItem[] }>(preview || !picking || !workspace ? null : '/products',
    workspace, onSessionExpired);
  const [draft, setDraft] = useState<BatchDraft>(EMPTY);
  const [editing, setEditing] = useState<Batch | null>(null);
  const [edit, setEdit] = useState<BatchDraft>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const reporting = useFormCurrency('').value;

  // ponytail: not useRunner, because a 409 must also reload the list and success resets three states
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); list.retry(); setEditing(null); setDraft(EMPTY); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) list.retry();
    } finally { setBusy(false); }
  }
  function create(event: FormEvent) {
    event.preventDefault();
    void run(() => send('POST', `/variants/${variantId}/cost-batches`, workspace, csrf,
      { ...draft, currency: draft.currency || reporting, comment: draft.comment || null }));
  }
  function save(batch: Batch) {
    void run(() => send('PATCH', `/cost-batches/${batch.id}`, workspace, csrf, {
      revision: batch.revision, receipt_date: edit.receipt_date, unit_cost: edit.unit_cost,
      currency: edit.currency, comment: edit.comment || null }));
  }
  function remove(batch: Batch) {
    void run(() => send('DELETE', `/cost-batches/${batch.id}?revision=${batch.revision}`, workspace, csrf));
  }

  if (preview) return <Panel title="Cost batches"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to edit cost batches" /></Panel>;
  if (picking) return <Panel title="Choose a product">
    {products.error && <ErrorState message={products.error} retry={products.retry} />}
    {products.loading && !products.data && <Text tone="muted" size="sm">Loading products…</Text>}
    {products.data && !products.data.items.length && <EmptyState title="No products yet"
      detail="Products appear once they are created or imported for this workspace." />}
    <div className="flex flex-wrap gap-2">{(products.data?.items ?? []).map(p =>
      <Button key={p.variant_id} variant="secondary" className="py-2 text-left" onClick={() => onOpenBatches(p.variant_id)}>
        <span className="min-w-0 whitespace-normal">{p.title} · {p.sku}</span></Button>)}</div>
  </Panel>;

  const columns: DataColumn<Batch>[] = [
    { key: 'date', header: 'Starts on', rowHeader: true, cell: b => b.receipt_date },
    { key: 'scope', header: 'Scope', cell: b => b.store_id ? 'One store' : 'All channels' },
    { key: 'cost', header: 'Unit cost', align: 'right', cell: b => <MoneyText value={b.unit_cost} /> },
    { key: 'comment', header: 'Comment', cell: b => b.comment ?? '—' },
    { key: 'source', header: 'Source', cell: b => SOURCE_LABELS[b.source] ?? b.source },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: b => !readOnly && <div className="flex flex-wrap gap-2">
      <Button variant="secondary" aria-label={`Edit batch starting ${b.receipt_date}`} onClick={() => {
        setEditing(b); setEdit({ receipt_date: b.receipt_date, unit_cost: b.unit_cost.amount,
          currency: b.unit_cost.currency, comment: b.comment ?? '' });
      }}>Edit</Button>
      <ConfirmDelete name={`batch starting ${b.receipt_date}`} busy={busy} onConfirm={() => remove(b)} />
    </div> },
  ];

  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot edit costs.</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {!readOnly && <form onSubmit={create} aria-label="Add cost batch">
      <Panel title="Add cost batch"
        footer="Applies to profit for sales on or after the start date, until the next batch">
        <div className="flex flex-col items-start gap-4">
          <BatchFields value={draft} onChange={setDraft} />
          <Button type="submit" loading={busy} icon={<Plus size={16} aria-hidden="true" />}>Add batch</Button>
        </div>
      </Panel></form>}
    {editing && !readOnly && <Panel title="Edit cost batch" description={`Starts on ${editing.receipt_date}`}>
      <div className="flex flex-col items-start gap-4">
        <BatchFields value={edit} onChange={setEdit} />
        <div className="flex gap-2">
          <Button disabled={busy} onClick={() => save(editing)}>Save</Button>
          <Button variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
        </div>
      </div></Panel>}
    <Panel title="Cost batches" flush description={list.data
      && `${list.data.variant.title} · ${list.data.variant.sku} · method: cost per period`}>
      <DataTable caption="Cost batches, newest first" columns={columns} rows={list.data?.items ?? []} rowKey={b => b.id}
        loading={list.loading && !list.data}
        empty={{ title: 'No cost batches',
          detail: 'Sales of this product show COGS as missing until a batch covers them' }} />
    </Panel>
  </div>;
}
