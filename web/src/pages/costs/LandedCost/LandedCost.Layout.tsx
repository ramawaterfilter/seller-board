import { useState, type FormEvent } from 'react';
import { Pencil } from 'lucide-react';
import { Badge, Button, Checkbox, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { Batch, ElementsDraft, LandedCostProps } from './LandedCost.Types';

/* Landed-cost elements per cost batch (SCR-022, CALC-008, replica M11a). The API does every
   calculation; amounts are typed as text and sent as decimal strings. */
const ELEMENTS: [string, string][] = [['purchase', 'Purchase'], ['freight', 'Freight'], ['duty', 'Duty'], ['insurance', 'Insurance'],
  ['inbound', 'Inbound handling'], ['other', 'Other']];
const SIGNED = '^-?\\d{1,14}(\\.\\d{1,4})?$';
const UNITS = '^\\d{1,10}(\\.\\d{1,4})?$';

export function LandedCost(p: LandedCostProps) {
  const list = useApiGet<{ items: Batch[] }>(p.preview || !p.workspace ? null : '/landed-cost', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, list.retry);
  const [open, setOpen] = useState('');
  const [draft, setDraft] = useState<ElementsDraft>({ units: '', duty: 'in_cogs', rows: {}, day: '', final: false });
  if (p.preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to manage product costs." />;

  function edit(b: Batch) {
    setOpen(b.id);
    const rows: Record<string, string> = {};
    for (const e of b.elements) rows[e.element] = e.amount.amount;
    setDraft({ units: b.units_received ?? '', duty: b.duty_policy, rows, day: b.elements[0]?.element_date ?? b.receipt_date,
      final: b.elements.length > 0 && b.elements.every(e => e.final) });
  }
  function save(b: Batch, e: FormEvent) {
    e.preventDefault();
    const elements = ELEMENTS.filter(([k]) => draft.rows[k]).map(([k]) => ({ element: k, amount: draft.rows[k], currency: b.currency,
      element_date: draft.day, final: draft.final }));
    void run(() => send('PUT', `/cost-batches/${b.id}/elements`, p.workspace, p.csrf, { revision: b.revision, units_received: draft.units,
      duty_policy: draft.duty, elements })).then(ok => { if (ok) setOpen(''); });
  }

  const items = list.data?.items ?? [];
  const editing = items.find(b => b.id === open);
  const columns: DataColumn<Batch>[] = [
    { key: 'batch', header: 'Batch', rowHeader: true, cell: b => <>{b.sku}<Text block tone="muted" size="xs">{b.title}</Text></> },
    { key: 'received', header: 'Received', cell: b => b.receipt_date },
    { key: 'units', header: 'Units', align: 'right', cell: b => b.units_received ?? '—' },
    ...ELEMENTS.slice(0, 4).map(([k, l]): DataColumn<Batch> => ({ key: k, header: l, align: 'right', cell: b => {
      const el = b.elements.find(e => e.element === k);
      return el ? <MoneyText value={el.amount} /> : '—';
    } })),
    { key: 'unit-cost', header: 'Unit cost', align: 'right', cell: b => <MoneyText value={b.unit_cost} /> },
    { key: 'status', header: 'Status', cell: b => b.landed
      ? <Badge tone={b.cost_status === 'actual' ? 'success' : 'warning'} label={b.cost_status === 'actual' ? 'Final' : 'Estimate'} />
      : <Text tone="muted" size="xs">Unit cost entered</Text> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: b => !p.readOnly && <Button variant="secondary"
      icon={<Pencil size={16} aria-hidden="true" />} aria-label={`Edit elements of ${b.sku} ${b.receipt_date}`} onClick={() => edit(b)}>
      Edit elements</Button> },
  ];

  return <div className="flex flex-col gap-4">
    {(error || list.error) && <ErrorState message={error || list.error!} retry={list.error ? list.retry : undefined} />}
    {editing && <Panel title={`Elements for ${editing.sku} · ${editing.receipt_date}`}
      footer={<>Unit cost = (purchase + freight + duty + insurance + inbound + other) ÷ units. A negative amount is a supplier credit.
        Duty booked as an expense is left out here so it is never counted twice. Until every amount is final the cost shows as an estimate.</>}>
      <form aria-label={`Landed-cost elements for ${editing.sku}`} onSubmit={e => save(editing, e)} className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Units received">{c => <Input {...c} autoFocus required inputMode="decimal" pattern={UNITS}
            value={draft.units} onChange={e => setDraft({ ...draft, units: e.target.value.trim() })} />}</Field>
          {ELEMENTS.map(([k, l]) => <Field key={k} label={`${l} (${editing.currency})`}>{c => <Input {...c} inputMode="decimal" pattern={SIGNED}
            value={draft.rows[k] ?? ''} onChange={e => setDraft({ ...draft, rows: { ...draft.rows, [k]: e.target.value.trim() } })} />}</Field>)}
          <Field label="Element date">{c => <Input {...c} type="date" required value={draft.day}
            onChange={e => setDraft({ ...draft, day: e.target.value })} />}</Field>
          <Field label="Duty">{c => <Select {...c} value={draft.duty} onChange={e => setDraft({ ...draft, duty: e.target.value })}>
            <option value="in_cogs">In COGS</option><option value="expense">Booked as an expense</option></Select>}</Field>
        </div>
        <Checkbox label="All amounts final" checked={draft.final} onChange={e => setDraft({ ...draft, final: e.target.checked })} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={busy}>Save elements</Button>
          <Button variant="secondary" onClick={() => setOpen('')}>Cancel</Button>
        </div>
      </form>
    </Panel>}
    <Panel title="Landed cost per batch" flush>
      <DataTable caption="Cost batches with landed-cost elements" columns={columns} rows={items} rowKey={b => b.id}
        loading={list.loading && !list.data} empty={{ title: 'No cost batches', detail: 'Add a batch under COGS batches first.' }} />
    </Panel>
  </div>;
}
