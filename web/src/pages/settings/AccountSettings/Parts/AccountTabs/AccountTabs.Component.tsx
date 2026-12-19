// SCR-101 Account settings tabs (M11b): Tax, Calculation logic, Retention, Privacy, History.
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Save } from 'lucide-react';
import { api } from '../../../../../services/http';
import { Button, Checkbox, Input, Select, Text, Textarea, When } from '../../../../../components/atoms';
import { Field, Notice, Panel } from '../../../../../components/molecules';
import { DataTable, type DataColumn } from '../../../../../components/organisms';
import type { AuditRow, Fail, PrivacyRequest, TabStore, Write } from './AccountTabs.Types';

export const ACCOUNT_TABS = [
  { id: 'entity', label: 'Entity & market' }, { id: 'tax', label: 'Tax' }, { id: 'calc', label: 'Calculation logic' },
  { id: 'periods', label: 'Periods' }, { id: 'retention', label: 'Retention' }, { id: 'privacy', label: 'Privacy' },
  { id: 'history', label: 'History' },
] as const;
export type AccountTab = typeof ACCOUNT_TABS[number]['id'];

const value = (event: FormEvent<HTMLFormElement>, name: string) =>
  String(new FormData(event.currentTarget).get(name) ?? '');
const saveIcon = <Save size={16} aria-hidden="true" />;

export function TaxTab({ stores, disabled, write }: { stores: TabStore[]; disabled: boolean; write: Write }) {
  return <Panel title="Tax basis per store" footer="Affects CALC-025 (tax presentation in both P&L views) and CALC-052 (taxable
    shipping). Closed periods are not restated; the change applies from the earliest open period.">
    <div className="flex flex-col gap-4">
      {!stores.length && <Text tone="muted">No stores yet</Text>}
      {stores.map(store => <form key={`${store.id}-${store.revision}`} className="flex flex-wrap items-end gap-3"
        onSubmit={event => {
          event.preventDefault();
          void write('PATCH', `/stores/${store.id}`, { revision: store.revision, tax_basis: value(event, 'tax_basis') },
            `Tax basis saved for ${store.name}.`);
        }}>
        <Field label={`${store.name}: tax basis`} className="w-full max-w-sm">{p =>
          <Select {...p} name="tax_basis" defaultValue={store.tax_basis ?? 'inclusive'} disabled={disabled}>
            <option value="inclusive">Prices include tax</option>
            <option value="exclusive">Prices exclude tax</option>
          </Select>}</Field>
        <Button type="submit" disabled={disabled} icon={saveIcon} aria-label={`Save tax basis for ${store.name}`}>Save</Button>
      </form>)}
    </div>
  </Panel>;
}

export function CalcTab({ stores, disabled, write }: { stores: TabStore[]; disabled: boolean; write: Write }) {
  // ponytail: B2B stores have no shipping or marketplace refunds, same filter as the refunds report.
  const channelStores = stores.filter(store => store.channel !== 'b2b');
  return <Panel title="Calculation logic per store" footer="Changes apply to open periods only; closed periods are not restated.">
    <div className="flex flex-col gap-6">
      {!channelStores.length && <Text tone="muted">No channel stores yet</Text>}
      {channelStores.map(store => <div key={`${store.id}-${store.revision}`} className="flex flex-col gap-4">
        <h3 className="m-0"><Text size="md" weight="medium">{store.name}</Text></h3>
        <form className="flex flex-wrap items-end gap-3" onSubmit={event => {
          event.preventDefault();
          void write('PATCH', `/stores/${store.id}/shipping-policy`,
            { revision: store.revision, shipping_policy: value(event, 'shipping_policy') },
            `Mixed-order shipping rule saved for ${store.name}.`);
        }}>
          <Field label="Shipping cost for multi-product orders" hint="Affects CALC-020" className="w-full max-w-sm">{p =>
            <Select {...p} name="shipping_policy" defaultValue={store.shipping_policy ?? 'sum'} disabled={disabled}>
              <option value="sum">Sum of the items</option>
              <option value="highest">Highest item only</option>
            </Select>}</Field>
          <Button type="submit" disabled={disabled} icon={saveIcon}
            aria-label={`Save shipping rule for ${store.name}`}>Save</Button>
        </form>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={event => {
          event.preventDefault();
          void write('PUT', `/stores/${store.id}/refund-settings`, {
            revision: store.revision,
            refund_booking: value(event, 'refund_booking'),
            refunded_cogs_policy: value(event, 'refunded_cogs_policy'),
            pending_returns_unsellable: new FormData(event.currentTarget).get('pending_returns_unsellable') === 'on',
          }, `Refund settings saved for ${store.name}.`);
        }}>
          <Field label="Book refunds in the month of" hint="Affects CALC-082">{p =>
            <Select {...p} name="refund_booking" defaultValue={store.refund_booking ?? 'refund_date'} disabled={disabled}>
              <option value="refund_date">The refund</option>
              <option value="order_date">The original order</option>
            </Select>}</Field>
          <Field label="Give COGS back for" hint="Affects CALC-009 (COGS restoration)">{p =>
            <Select {...p} name="refunded_cogs_policy" defaultValue={store.refunded_cogs_policy ?? 'only_restocked'}
              disabled={disabled}>
              <option value="only_restocked">Restocked returns only</option>
              <option value="zero_for_all">Every refunded item</option>
            </Select>}</Field>
          <Checkbox name="pending_returns_unsellable" defaultChecked={store.pending_returns_unsellable ?? true}
            disabled={disabled} label="Assume pending returns are unsellable" className="sm:col-span-2" />
          <div className="sm:col-span-2">
            <Button type="submit" disabled={disabled} icon={saveIcon}
              aria-label={`Save refund settings for ${store.name}`}>Save</Button>
          </div>
        </form>
      </div>)}
    </div>
  </Panel>;
}

export function RetentionTab({ revision, months, disabled, write }: {
  revision: number; months: number | null | undefined; disabled: boolean; write: Write;
}) {
  return <Panel title="Data retention" footer="Allowed range is 18 to 120 months. Personal data is kept for at most 30 days;
    that window is fixed and not configurable.">
    <form key={revision} className="flex flex-wrap items-end gap-3" onSubmit={event => {
      event.preventDefault();
      void write('PATCH', '/workspace/settings',
        { revision, retention_months: Number(value(event, 'retention_months')) }, 'Retention saved.');
    }}>
      <Field label="Keep business data for (months)" className="w-full max-w-xs">{p =>
        <Input {...p} name="retention_months" type="number" min={18} max={120} step={1} required
          defaultValue={months ?? 18} disabled={disabled} />}</Field>
      <Button type="submit" disabled={disabled} icon={saveIcon}>Save retention</Button>
    </form>
  </Panel>;
}

// due_by may be a business date (YYYY-MM-DD) or an instant.
const Due = ({ value: v, tz }: { value: string; tz: string }) =>
  /^\d{4}-\d{2}-\d{2}$/.test(v) ? <span>{v}</span> : <When value={v} tz={tz} />;

export function PrivacyTab({ workspace, tz, disabled, write, fail }: {
  workspace: string; tz: string; disabled: boolean; write: Write; fail: Fail;
}) {
  const [items, setItems] = useState<PrivacyRequest[]>([]);
  const [note, setNote] = useState('');
  const [confirmDeletion, setConfirmDeletion] = useState(false);
  // signal: the mount load is cancelled on unmount / workspace change (no stale response)
  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const body = await api<{ items: PrivacyRequest[] }>('/privacy-requests',
        { headers: { 'X-Workspace-Id': workspace }, signal });
      if (!signal?.aborted) setItems(body.items);
    } catch (err) { if (!signal?.aborted) fail(err, 'Could not load privacy requests.'); }
  }, [workspace, fail]);
  useEffect(() => { const abort = new AbortController(); void load(abort.signal); return () => abort.abort(); }, [load]);

  async function request(kind: 'export' | 'deletion') {
    setConfirmDeletion(false);
    const label = kind === 'export' ? 'Data export' : 'Deletion';
    if (await write('POST', '/privacy-requests', { kind, note: note.trim() },
      `${label} request recorded. It is answered within 30 days.`, false)) {
      setNote(''); await load();
    }
  }
  const columns: DataColumn<PrivacyRequest>[] = [
    { key: 'kind', header: 'Request', cell: item => (item.kind === 'export' ? 'Data export' : 'Deletion') },
    { key: 'requested', header: 'Requested', cell: item => <When value={item.requested_at} tz={tz} /> },
    { key: 'due', header: 'Due by', cell: item => <Due value={item.due_by} tz={tz} /> },
    { key: 'note', header: 'Note', cell: item => item.note || '—' },
  ];

  return <Panel title="Privacy requests" flush>
    <form className="flex flex-col gap-3 px-4 sm:px-5" onSubmit={event => event.preventDefault()}>
      <Field label="Note (optional)">{p => <Textarea {...p} name="note" maxLength={500} rows={3} value={note}
        disabled={disabled} onChange={event => setNote(event.target.value)} />}</Field>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={disabled} onClick={() => void request('export')}>Request a data export</Button>
        {confirmDeletion
          ? <>
            <Button variant="danger" disabled={disabled} onClick={() => void request('deletion')}>Confirm deletion request</Button>
            <Button variant="ghost" onClick={() => setConfirmDeletion(false)}>Cancel</Button>
          </>
          : <Button variant="secondary" disabled={disabled} onClick={() => setConfirmDeletion(true)}>Request deletion</Button>}
      </div>
      {confirmDeletion && <Notice tone="warning">A deletion request removes this workspace's data once it is processed.
        Press "Confirm deletion request" to record it.</Notice>}
    </form>
    <DataTable caption="Privacy requests" columns={columns} rows={items} rowKey={item => item.id} className="mt-4"
      empty={{ title: 'No privacy requests yet' }} />
  </Panel>;
}

const short = (v: unknown, cap = 40) => {
  const s = v === null || v === undefined ? '—' : typeof v === 'string' ? v : JSON.stringify(v);
  return s.length > cap ? `${s.slice(0, cap - 1)}…` : s;
};
/** `key: old → new` for changed keys only, capped so large objects never dump. */
export function describeChange(before: unknown, after: unknown, cap = 200): string {
  const obj = (v: unknown) => (v && typeof v === 'object' && !Array.isArray(v) ? v as Record<string, unknown> : {});
  const b = obj(before); const a = obj(after);
  const keys = [...new Set([...Object.keys(b), ...Object.keys(a)])]
    .filter(key => JSON.stringify(b[key]) !== JSON.stringify(a[key]));
  const text = keys.map(key => `${key}: ${short(b[key])} → ${short(a[key])}`).join('; ');
  return !text ? '—' : text.length > cap ? `${text.slice(0, cap - 1)}…` : text;
}

export function HistoryTab({ workspace, tz, fail }: { workspace: string; tz: string; fail: Fail }) {
  const [items, setItems] = useState<AuditRow[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async (before?: string, signal?: AbortSignal) => {
    setLoading(true);
    try {
      const page = await api<{ items: AuditRow[]; next_before_id: string | null }>(
        `/audit-log?limit=50${before ? `&before_id=${encodeURIComponent(before)}` : ''}`,
        { headers: { 'X-Workspace-Id': workspace }, signal });
      if (signal?.aborted) return;
      setItems(current => before ? [...current, ...page.items] : page.items);
      setNext(page.next_before_id);
    } catch (err) { if (!signal?.aborted) fail(err, 'Could not load the change history.'); }
    finally { if (!signal?.aborted) setLoading(false); }
  }, [workspace, fail]);
  useEffect(() => { const abort = new AbortController(); void load(undefined, abort.signal); return () => abort.abort(); }, [load]);

  const columns: DataColumn<AuditRow>[] = [
    { key: 'when', header: 'When', cell: row => <When value={row.occurred_at} tz={tz} /> },
    { key: 'who', header: 'Who', cell: row => row.actor_email ?? row.actor_kind },
    { key: 'what', header: 'What', cell: row => <>{row.action}<Text size="xs" tone="muted" block>{row.entity_type}</Text></> },
    { key: 'change', header: 'Change', cell: row => <Text size="xs">{describeChange(row.before, row.after)}</Text> },
  ];
  return <Panel title="Change history" flush footer={next && <Button variant="secondary" disabled={loading}
    onClick={() => void load(next)}>Load more</Button>}>
    <DataTable caption="Audit log of workspace changes" columns={columns} rows={items} rowKey={row => row.id}
      loading={loading && !items.length} empty={{ title: 'No recorded changes yet' }} />
  </Panel>;
}
