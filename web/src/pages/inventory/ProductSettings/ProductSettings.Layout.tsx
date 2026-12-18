import { useState, type FormEvent } from 'react';
import { Button, Checkbox, Input, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import { useApiGet } from '../../../hooks/useApiGet';
import type { ProductSettingsProps, Settings, Supplier } from './ProductSettings.Types';

/* Product planning settings (WP-15, SCR-137): lead-time parts, target and safety stock, MOQ /
   carton rounding, growth, seasonality and velocity weights; saved with the revision. */
const INTS = ['mfg_days', 'ship_days', 'buffer_days', 'target_days', 'safety_stock', 'moq', 'carton'] as const;

export function ProductSettings({ workspace, csrf, preview, readOnly, onSessionExpired, variantId }: ProductSettingsProps) {
  const current = useApiGet<Settings>(preview || !workspace ? null : `/inventory/products/${variantId}/settings`, workspace, onSessionExpired);
  const suppliers = useApiGet<{ items: Supplier[] }>(preview || !workspace ? null : '/inventory/suppliers', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, current.retry);
  const [edit, setEdit] = useState<Partial<Record<keyof Settings, string | boolean>>>({});
  const [saved, setSaved] = useState(false);
  if (preview) return <Panel title="Planning settings"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load inventory" /></Panel>;
  const s = current.data;
  if (!s) return current.error ? <ErrorState message={current.error} retry={current.retry} />
    : <div role="status"><Text tone="muted">Loading settings…</Text></div>;
  const val = (k: keyof Settings) => (k in edit ? edit[k] : s[k]) as string | number | boolean | null;
  const weights = (edit.weights as string | undefined) ?? s.weights.join(', ');
  function submit(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { revision: s!.revision, supplier_id: val('supplier_id') || null,
      growth_pct: String(val('growth_pct')), season: String(val('season')), pipeline_basis: !!val('pipeline_basis'),
      weights: weights.split(',').map(w => w.trim()) };
    for (const k of INTS) { const v = val(k); body[k] = v === '' || v === null ? null : Number(v); }
    void run(() => send('PUT', `/inventory/products/${variantId}/settings`, workspace, csrf, body))
      .then(ok => { if (ok) { setEdit({}); setSaved(true); } });
  }
  const num = (k: typeof INTS[number], label: string) => <Field label={label}>{c => <Input {...c} inputMode="numeric"
    pattern="^\d{0,7}$" disabled={readOnly} value={String(val(k) ?? '')} onChange={e => setEdit({ ...edit, [k]: e.target.value.trim() })} />}</Field>;
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change inventory</Notice>}
    {error && <ErrorState message={error} />}
    {saved && <Notice tone="success">Saved. The planner uses the new settings on its next load.</Notice>}
    <Panel title="Planning settings" onSubmit={submit}
      footer="Weights must add up to 1. The default “next order in” counts available + reserved stock only.">
      <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Supplier">{c => <Select {...c} disabled={readOnly} value={String(val('supplier_id') ?? '')}
          onChange={e => setEdit({ ...edit, supplier_id: e.target.value })}><option value="">None</option>
          {(suppliers.data?.items ?? []).map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>}</Field>
        {num('mfg_days', 'Manufacturing days')}{num('ship_days', 'Shipping days')}{num('buffer_days', 'Buffer days')}
        {num('target_days', 'Target stock days')}{num('safety_stock', 'Safety stock (units)')}{num('moq', 'MOQ (units)')}{num('carton', 'Carton size')}
        <Field label="Growth (0.10 = 10%)">{c => <Input {...c} disabled={readOnly} pattern="^-?\d{1,2}(\.\d{1,6})?$"
          value={String(val('growth_pct'))} onChange={e => setEdit({ ...edit, growth_pct: e.target.value.trim() })} />}</Field>
        <Field label="Seasonality factor (1 = no change)">{c => <Input {...c} disabled={readOnly} pattern="^\d{1,2}(\.\d{1,6})?$"
          value={String(val('season'))} onChange={e => setEdit({ ...edit, season: e.target.value.trim() })} />}</Field>
        <Field label="Velocity weights 3/7/30/60/180 days" className="sm:col-span-2">{c => <Input {...c} disabled={readOnly}
          value={weights} onChange={e => setEdit({ ...edit, weights: e.target.value })} />}</Field>
        <Checkbox className="sm:col-span-2" disabled={readOnly} checked={!!val('pipeline_basis')}
          onChange={e => setEdit({ ...edit, pipeline_basis: e.target.checked })}
          label="Count incoming and ordered stock in “next order in”" />
        {!readOnly && <div><Button type="submit" disabled={busy}>Save</Button></div>}
      </div>
    </Panel>
  </div>;
}
