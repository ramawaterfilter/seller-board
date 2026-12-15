// SCR-101 Account settings tabs (M11b): Tax, Calculation logic, Retention, Privacy, History.
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Calculator, Clock3, History, Percent, Save, ShieldCheck } from 'lucide-react';
import { api } from '../../api';
import { When } from '../../components/ui';

export interface TabStore {
  id: string;
  name: string;
  channel: string;
  revision: number;
  tax_basis?: 'inclusive' | 'exclusive' | null;
  shipping_policy?: 'sum' | 'highest' | null;
  refund_booking?: 'refund_date' | 'order_date' | null;
  refunded_cogs_policy?: 'only_restocked' | 'zero_for_all' | null;
  pending_returns_unsellable?: boolean | null;
}
/** Sends one write; on success sets the notice and (unless told otherwise) reloads the page data. */
export type Write = (method: 'PATCH' | 'PUT' | 'POST', path: string, body: object, success: string,
  reloadAfter?: boolean) => Promise<boolean>;
type Fail = (err: unknown, fallback: string) => void;

export const ACCOUNT_TABS = [
  ['entity', 'Entity & market'], ['tax', 'Tax'], ['calc', 'Calculation logic'],
  ['retention', 'Retention'], ['privacy', 'Privacy'], ['history', 'History'],
] as const;
export type AccountTab = typeof ACCOUNT_TABS[number][0];

export function AccountTabList({ active, onSelect }: { active: AccountTab; onSelect: (tab: AccountTab) => void }) {
  return <div className="view-tabs" role="tablist" aria-label="Account settings sections">
    {ACCOUNT_TABS.map(([id, label]) => <button key={id} type="button" role="tab" id={`acct-tab-${id}`}
      aria-selected={id === active} aria-controls={`acct-panel-${id}`}
      className={`view-tab${id === active ? ' active' : ''}`} onClick={() => onSelect(id)}>{label}</button>)}
  </div>;
}

const value = (event: FormEvent<HTMLFormElement>, name: string) =>
  String(new FormData(event.currentTarget).get(name) ?? '');

export function TaxTab({ stores, disabled, write }: { stores: TabStore[]; disabled: boolean; write: Write }) {
  return <section className="panel settings-panel" aria-labelledby="tax-heading">
    <h2 id="tax-heading"><Percent size={19} />Tax basis per store</h2>
    {!stores.length && <p className="tiny">No stores yet.</p>}
    {stores.map(store => <form key={`${store.id}-${store.revision}`} onSubmit={event => {
      event.preventDefault();
      void write('PATCH', `/stores/${store.id}`, { revision: store.revision, tax_basis: value(event, 'tax_basis') },
        `Tax basis saved for ${store.name}.`);
    }}>
      <label>{store.name}: tax basis
        <select name="tax_basis" defaultValue={store.tax_basis ?? 'inclusive'} disabled={disabled}>
          <option value="inclusive">Prices include tax</option>
          <option value="exclusive">Prices exclude tax</option>
        </select></label>
      <div className="inline-actions">
        <button className="primary-button" disabled={disabled} aria-label={`Save tax basis for ${store.name}`}>
          Save <Save size={15} /></button></div>
    </form>)}
    <p className="tiny">Affects CALC-025 (tax presentation in both P&L views) and CALC-052 (taxable
      shipping). Closed periods are not restated; the change applies from the earliest open period.</p>
  </section>;
}

export function CalcTab({ stores, disabled, write }: { stores: TabStore[]; disabled: boolean; write: Write }) {
  // ponytail: B2B stores have no shipping or marketplace refunds, same filter as the refunds report.
  const channelStores = stores.filter(store => store.channel !== 'b2b');
  return <section className="panel settings-panel" aria-labelledby="calc-heading">
    <h2 id="calc-heading"><Calculator size={19} />Calculation logic per store</h2>
    {!channelStores.length && <p className="tiny">No channel stores yet.</p>}
    {channelStores.map(store => <div key={`${store.id}-${store.revision}`}>
      <h3>{store.name}</h3>
      <form onSubmit={event => {
        event.preventDefault();
        void write('PATCH', `/stores/${store.id}/shipping-policy`,
          { revision: store.revision, shipping_policy: value(event, 'shipping_policy') },
          `Mixed-order shipping rule saved for ${store.name}.`);
      }}>
        <label>Shipping cost for multi-product orders
          <select name="shipping_policy" defaultValue={store.shipping_policy ?? 'sum'} disabled={disabled}>
            <option value="sum">Sum of the items</option>
            <option value="highest">Highest item only</option>
          </select></label>
        <p className="tiny">Affects CALC-020.</p>
        <div className="inline-actions">
          <button className="primary-button" disabled={disabled}
            aria-label={`Save shipping rule for ${store.name}`}>Save <Save size={15} /></button></div>
      </form>
      <form onSubmit={event => {
        event.preventDefault();
        void write('PUT', `/stores/${store.id}/refund-settings`, {
          revision: store.revision,
          refund_booking: value(event, 'refund_booking'),
          refunded_cogs_policy: value(event, 'refunded_cogs_policy'),
          pending_returns_unsellable: new FormData(event.currentTarget).get('pending_returns_unsellable') === 'on',
        }, `Refund settings saved for ${store.name}.`);
      }}>
        <label>Book refunds in the month of
          <select name="refund_booking" defaultValue={store.refund_booking ?? 'refund_date'} disabled={disabled}>
            <option value="refund_date">The refund</option>
            <option value="order_date">The original order</option>
          </select></label>
        <p className="tiny">Affects CALC-082.</p>
        <label>Give COGS back for
          <select name="refunded_cogs_policy" defaultValue={store.refunded_cogs_policy ?? 'only_restocked'} disabled={disabled}>
            <option value="only_restocked">Restocked returns only</option>
            <option value="zero_for_all">Every refunded item</option>
          </select></label>
        <label><span><input type="checkbox" name="pending_returns_unsellable"
          defaultChecked={store.pending_returns_unsellable ?? true} disabled={disabled} /> Assume pending
          returns are unsellable</span></label>
        <p className="tiny">Affects CALC-009 (COGS restoration).</p>
        <div className="inline-actions">
          <button className="primary-button" disabled={disabled}
            aria-label={`Save refund settings for ${store.name}`}>Save <Save size={15} /></button></div>
      </form>
    </div>)}
    <p className="tiny">Changes apply to open periods only; closed periods are not restated.</p>
  </section>;
}

export function RetentionTab({ revision, months, disabled, write }: {
  revision: number; months: number | null | undefined; disabled: boolean; write: Write;
}) {
  return <section className="panel settings-panel" aria-labelledby="retention-heading">
    <h2 id="retention-heading"><Clock3 size={19} />Data retention</h2>
    <form key={revision} onSubmit={event => {
      event.preventDefault();
      void write('PATCH', '/workspace/settings',
        { revision, retention_months: Number(value(event, 'retention_months')) }, 'Retention saved.');
    }}>
      <label>Keep business data for (months)
        <input name="retention_months" type="number" min={18} max={120} step={1} required
          defaultValue={months ?? 18} disabled={disabled} /></label>
      <div className="inline-actions">
        <button className="primary-button" disabled={disabled}>Save retention <Save size={15} /></button></div>
    </form>
    <p className="tiny">Allowed range is 18 to 120 months. Personal data is kept for at most 30 days;
      that window is fixed and not configurable.</p>
  </section>;
}

interface PrivacyRequest { id: string; kind: 'export' | 'deletion'; note: string | null; requested_at: string; due_by: string }

// due_by may be a business date (YYYY-MM-DD) or an instant.
const Due = ({ value: v, tz }: { value: string; tz: string }) =>
  /^\d{4}-\d{2}-\d{2}$/.test(v) ? <span>{v}</span> : <When value={v} tz={tz} />;

export function PrivacyTab({ workspace, tz, disabled, write, fail }: {
  workspace: string; tz: string; disabled: boolean; write: Write; fail: Fail;
}) {
  const [items, setItems] = useState<PrivacyRequest[]>([]);
  const [note, setNote] = useState('');
  const [confirmDeletion, setConfirmDeletion] = useState(false);
  const load = useCallback(async () => {
    try {
      setItems((await api<{ items: PrivacyRequest[] }>('/privacy-requests',
        { headers: { 'X-Workspace-Id': workspace } })).items);
    } catch (err) { fail(err, 'Could not load privacy requests.'); }
  }, [workspace, fail]);
  useEffect(() => { void load(); }, [load]);

  async function request(kind: 'export' | 'deletion') {
    setConfirmDeletion(false);
    const label = kind === 'export' ? 'Data export' : 'Deletion';
    if (await write('POST', '/privacy-requests', { kind, note: note.trim() },
      `${label} request recorded. It is answered within 30 days.`, false)) {
      setNote(''); await load();
    }
  }

  return <section className="panel settings-panel" aria-labelledby="privacy-heading">
    <h2 id="privacy-heading"><ShieldCheck size={19} />Privacy requests</h2>
    <form onSubmit={event => event.preventDefault()}>
      <label>Note (optional)
        <textarea name="note" maxLength={500} rows={3} value={note} disabled={disabled}
          onChange={event => setNote(event.target.value)} /></label>
      <div className="inline-actions">
        <button type="button" className="secondary-button" disabled={disabled}
          onClick={() => void request('export')}>Request a data export</button>
        {confirmDeletion
          ? <>
            <button type="button" className="primary-button" disabled={disabled}
              onClick={() => void request('deletion')}>Confirm deletion request</button>
            <button type="button" className="secondary-button" onClick={() => setConfirmDeletion(false)}>Cancel</button>
          </>
          : <button type="button" className="secondary-button" disabled={disabled}
            onClick={() => setConfirmDeletion(true)}>Request deletion</button>}
      </div>
      {confirmDeletion && <p className="tiny" role="status">A deletion request removes this workspace's
        data once it is processed. Press "Confirm deletion request" to record it.</p>}
    </form>
    {!items.length ? <p className="tiny">No privacy requests yet.</p>
      : <div className="table-scroll"><table><caption className="sr-only">Privacy requests</caption>
        <thead><tr><th scope="col">Request</th><th scope="col">Requested</th><th scope="col">Due by</th>
          <th scope="col">Note</th></tr></thead>
        <tbody>{items.map(item => <tr key={item.id}>
          <td>{item.kind === 'export' ? 'Data export' : 'Deletion'}</td>
          <td><When value={item.requested_at} tz={tz} /></td>
          <td><Due value={item.due_by} tz={tz} /></td>
          <td>{item.note || '—'}</td></tr>)}</tbody></table></div>}
  </section>;
}

interface AuditRow {
  id: string; occurred_at: string; action: string; entity_type: string; entity_id: string | null;
  actor_email: string | null; actor_kind: string; before: unknown; after: unknown; trace_id: string | null;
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
  const load = useCallback(async (before?: string) => {
    setLoading(true);
    try {
      const page = await api<{ items: AuditRow[]; next_before_id: string | null }>(
        `/audit-log?limit=50${before ? `&before_id=${encodeURIComponent(before)}` : ''}`,
        { headers: { 'X-Workspace-Id': workspace } });
      setItems(current => before ? [...current, ...page.items] : page.items);
      setNext(page.next_before_id);
    } catch (err) { fail(err, 'Could not load the change history.'); }
    finally { setLoading(false); }
  }, [workspace, fail]);
  useEffect(() => { void load(); }, [load]);

  return <section className="panel settings-panel" aria-labelledby="history-heading">
    <h2 id="history-heading"><History size={19} />Change history</h2>
    {!items.length ? <p className="tiny" role="status">{loading ? 'Loading history…' : 'No recorded changes yet.'}</p>
      : <div className="table-scroll"><table><caption className="sr-only">Audit log of workspace changes</caption>
        <thead><tr><th scope="col">When</th><th scope="col">Who</th><th scope="col">What</th>
          <th scope="col">Change</th></tr></thead>
        <tbody>{items.map(row => <tr key={row.id}>
          <td><When value={row.occurred_at} tz={tz} /></td>
          <td>{row.actor_email ?? row.actor_kind}</td>
          <td>{row.action}<span className="tiny muted block">{row.entity_type}</span></td>
          <td className="tiny">{describeChange(row.before, row.after)}</td></tr>)}</tbody></table></div>}
    {next && <div className="inline-actions settings-link">
      <button className="secondary-button" disabled={loading} onClick={() => void load(next)}>Load more</button></div>}
  </section>;
}
