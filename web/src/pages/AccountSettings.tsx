import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  Building2, CircleCheck, Landmark, Plus, Save, Store as StoreIcon, Tag, TriangleAlert,
} from 'lucide-react';
import { api, ApiError, type Grant } from '../api';
import { EmptyState, ErrorNotice } from '../components/ui';
import {
  AccountTabList, CalcTab, HistoryTab, PrivacyTab, RetentionTab, TaxTab,
  type AccountTab, type TabStore, type Write,
} from './settings/AccountTabs';

interface WorkspaceSettings {
  id: string;
  name: string;
  reporting_currency: string;
  fx_policy: 'order' | 'posted' | 'settlement';
  timezone: string;
  period_start_day: number;
  fiscal_year_start_month: number;
  demo_mode: boolean;
  retention_months?: number | null;
  revision: number;
}
interface DirectoryStore extends TabStore {
  id: string;
  name: string;
  channel: string;
  market: string;
  currency: string;
  timezone: string;
  period_start_day: number;
  active: boolean;
  legal_entity_id: string | null;
  brand_id: string | null;
  revision: number;
}
interface DirectoryEntry {
  id: string;
  name: string;
  country?: string;
  active: boolean;
  revision: number;
}
type EntryKind = 'legal-entities' | 'brands';

const CHANNELS = ['amazon', 'shopify', 'b2b', 'walmart', 'ebay', 'tiktok_shop', 'other'];
const FX_LABELS: Record<WorkspaceSettings['fx_policy'], string> = {
  order: 'Rate on order date',
  posted: 'Rate on posting date',
  settlement: 'Rate on settlement date',
};
const timezones = (() => {
  try {
    return (Intl as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf?.('timeZone') ?? [];
  } catch {
    return [];
  }
})();

export function AccountSettings({ workspace, csrf, grants, preview, onSessionExpired }: {
  workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void;
}) {
  const [settings, setSettings] = useState<WorkspaceSettings | null>(null);
  const [stores, setStores] = useState<DirectoryStore[]>([]);
  const [entities, setEntities] = useState<DirectoryEntry[]>([]);
  const [brands, setBrands] = useState<DirectoryEntry[]>([]);
  const [loading, setLoading] = useState(!preview);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<DirectoryStore | null>(null);
  const [addingEntry, setAddingEntry] = useState<EntryKind | null>(null);
  const [editingEntry, setEditingEntry] = useState<{ kind: EntryKind; entry: DirectoryEntry } | null>(null);
  const [tab, setTab] = useState<AccountTab>('entity');
  const granted = (code: string) =>
    grants.some(g => ['*', code].includes(g.function_code) && g.product_scope === '*');
  const canManage = granted('users.manage');
  const canCost = granted('costing.write');
  const headers = { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf };

  const reload = useCallback(async (signal?: AbortSignal) => {
    if (preview) { setLoading(false); return; }
    try {
      const [current, storeDir, entityDir, brandDir] = await Promise.all([
        api<WorkspaceSettings>('/workspace/settings', { headers: { 'X-Workspace-Id': workspace }, signal }),
        api<{ stores: DirectoryStore[] }>('/stores', { headers: { 'X-Workspace-Id': workspace }, signal }),
        api<{ legal_entities: DirectoryEntry[] }>('/legal-entities', { headers: { 'X-Workspace-Id': workspace }, signal }),
        api<{ brands: DirectoryEntry[] }>('/brands', { headers: { 'X-Workspace-Id': workspace }, signal }),
      ]);
      if (signal?.aborted) return;
      setSettings(current); setStores(storeDir.stores);
      setEntities(entityDir.legal_entities); setBrands(brandDir.brands); setError('');
    } catch (err) {
      if (signal?.aborted) return;
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Could not load account settings.');
    } finally { if (!signal?.aborted) setLoading(false); }
  }, [workspace, preview, onSessionExpired]);

  useEffect(() => {
    const abort = new AbortController();
    void reload(abort.signal);
    return () => abort.abort();
  }, [reload]);

  const failure = useCallback((err: unknown, fallback: string) => {
    if (err instanceof ApiError && err.status === 401) onSessionExpired();
    else if (err instanceof ApiError && err.status === 409) {
      setNotice('Something changed on the server first. The latest values were reloaded — check them and try again.');
      void reload();
    } else setError(err instanceof Error ? err.message : fallback);
  }, [onSessionExpired, reload]);

  const write: Write = async (method, path, body, success, reloadAfter = true) => {
    setBusy(path); setError(''); setNotice('');
    try {
      await api(path, { method, headers, body: JSON.stringify(body) });
      setNotice(`${success} The change is recorded in the audit log.`);
      if (reloadAfter) await reload();
      return true;
    } catch (err) { failure(err, 'Could not save the change.'); return false; }
    finally { setBusy(''); }
  };

  async function saveSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings) return;
    const values = new FormData(event.currentTarget);
    setBusy('settings'); setError(''); setNotice('');
    try {
      const updated = await api<WorkspaceSettings>('/workspace/settings', {
        method: 'PATCH', headers,
        body: JSON.stringify({
          revision: settings.revision,
          name: String(values.get('name')),
          reporting_currency: String(values.get('reporting_currency')).trim().toUpperCase(),
          fx_policy: String(values.get('fx_policy')),
          timezone: String(values.get('timezone')).trim(),
          period_start_day: Number(values.get('period_start_day')),
          fiscal_year_start_month: Number(values.get('fiscal_year_start_month')),
        }),
      });
      setSettings(updated);
      setNotice('Account settings saved. The change is recorded in the audit log.');
    } catch (err) { failure(err, 'Could not save the settings.'); }
    finally { setBusy(''); }
  }

  async function saveEntry(kind: EntryKind, event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const editingNow = editingEntry?.kind === kind ? editingEntry.entry : null;
    const payload: Record<string, unknown> = { name: String(values.get('name')).trim() };
    if (kind === 'legal-entities') payload.country = String(values.get('country')).trim();
    setBusy(editingNow?.id ?? kind); setError(''); setNotice('');
    try {
      if (editingNow) {
        await api(`/${kind}/${editingNow.id}`, {
          method: 'PATCH', headers,
          body: JSON.stringify({ revision: editingNow.revision, ...payload }),
        });
        setNotice('Directory entry updated.');
      } else {
        await api(`/${kind}`, { method: 'POST', headers, body: JSON.stringify(payload) });
        setNotice('Directory entry added.');
      }
      setAddingEntry(null); setEditingEntry(null);
      await reload();
    } catch (err) { failure(err, 'Could not save the directory entry.'); }
    finally { setBusy(''); }
  }

  async function toggleEntry(kind: EntryKind, entry: DirectoryEntry) {
    setBusy(entry.id); setError(''); setNotice('');
    try {
      await api(`/${kind}/${entry.id}`, {
        method: 'PATCH', headers,
        body: JSON.stringify({ revision: entry.revision, active: !entry.active }),
      });
      setNotice(entry.active ? 'Archived. Existing rows keep pointing at it.' : 'Reactivated.');
      await reload();
    } catch (err) { failure(err, 'Could not change the status.'); }
    finally { setBusy(''); }
  }

  async function saveStore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings) return;
    const values = new FormData(event.currentTarget);
    const payload = {
      name: String(values.get('name')).trim(),
      channel: String(values.get('channel')),
      market: String(values.get('market')).trim().toUpperCase(),
      currency: String(values.get('currency')).trim().toUpperCase(),
      timezone: String(values.get('timezone')).trim(),
      period_start_day: Number(values.get('period_start_day')),
      legal_entity_id: String(values.get('legal_entity_id') ?? '') || null,
      brand_id: String(values.get('brand_id') ?? '') || null,
    };
    setBusy(editing?.id ?? 'new'); setError(''); setNotice('');
    try {
      if (editing) {
        await api(`/stores/${editing.id}`, {
          method: 'PATCH', headers,
          body: JSON.stringify({ revision: editing.revision, ...payload }),
        });
        setNotice('Store updated.');
      } else {
        await api('/stores', { method: 'POST', headers, body: JSON.stringify(payload) });
        setNotice('Store added to the directory.');
      }
      setAdding(false); setEditing(null);
      await reload();
    } catch (err) { failure(err, 'Could not save the store.'); }
    finally { setBusy(''); }
  }

  async function toggleActive(store: DirectoryStore) {
    setBusy(store.id); setError(''); setNotice('');
    try {
      await api(`/stores/${store.id}`, {
        method: 'PATCH', headers,
        body: JSON.stringify({ revision: store.revision, active: !store.active }),
      });
      setNotice(store.active ? 'Store archived. Existing rows keep pointing at it.' : 'Store reactivated.');
      await reload();
    } catch (err) { failure(err, 'Could not change the store status.'); }
    finally { setBusy(''); }
  }

  const disabled = preview || !canManage || !!busy;

  const lookup = (list: DirectoryEntry[], id: string | null) =>
    (id && list.find(entry => entry.id === id)?.name) || '—';

  const entryOptions = (list: DirectoryEntry[], current: string | null | undefined) =>
    list.filter(entry => entry.active || entry.id === current);

  function entrySection(kind: EntryKind, label: string, Icon: typeof Landmark,
    entries: DirectoryEntry[]) {
    const editingNow = editingEntry?.kind === kind ? editingEntry.entry : null;
    return <section className="panel settings-panel" aria-labelledby={`${kind}-heading`}>
      <h2 id={`${kind}-heading`}><Icon size={19} />{label}</h2>
      {(addingEntry === kind || editingNow) && canManage &&
        <form key={editingNow?.id ?? `${kind}-new`} onSubmit={event => void saveEntry(kind, event)}>
          <label>Name<input name="name" required maxLength={120}
            defaultValue={editingNow?.name} disabled={disabled} /></label>
          {kind === 'legal-entities' && <label>Country
            <input name="country" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9 _-]*"
              title="Country code, for example IN" defaultValue={editingNow?.country}
              disabled={disabled} /></label>}
          <div className="inline-actions">
            <button className="primary-button" disabled={disabled}>
              {editingNow ? 'Save' : 'Add'}{editingNow ? null : <Plus size={15} />}</button>
            <button className="secondary-button" type="button"
              onClick={() => { setEditingEntry(null); setAddingEntry(null); }}>Cancel</button>
          </div>
        </form>}
      {!entries.length ? <p className="tiny">No {label.toLowerCase()} yet.</p>
        : <div className="table-scroll"><table><caption className="sr-only">{label} in this workspace</caption>
          <thead><tr><th scope="col">Name</th>
            {kind === 'legal-entities' && <th scope="col">Country</th>}
            <th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
          <tbody>{entries.map(entry => <tr key={entry.id}>
            <td><strong>{entry.name}</strong></td>
            {kind === 'legal-entities' && <td>{entry.country}</td>}
            <td><span className="outline-badge">{entry.active ? 'active' : 'archived'}</span></td>
            <td><div className="inline-actions">
              <button className="text-button" disabled={disabled} onClick={() => {
                setEditingEntry({ kind, entry }); setAddingEntry(null);
              }}>Edit</button>
              <button className="text-button" disabled={disabled}
                onClick={() => void toggleEntry(kind, entry)}>
                {entry.active ? 'Archive' : 'Reactivate'}</button>
            </div></td></tr>)}</tbody></table></div>}
      {canManage && !addingEntry && !editingEntry && <div className="inline-actions settings-link">
        <button className="secondary-button" disabled={!!busy}
          onClick={() => { setAddingEntry(kind); setEditingEntry(null); }}>
          <Plus size={15} />Add {kind === 'legal-entities' ? 'legal entity' : 'brand'}</button></div>}
    </section>;
  }

  if (preview) {
    return <EmptyState title="Sign in to view account settings"
      detail="Preview shows the interface only and cannot read workspace configuration." />;
  }
  return <>
    <div className="page-heading"><div><span className="eyebrow">ACCOUNT SETTINGS</span>
      <h2>Entities, currency and stores</h2>
      <p>Workspace defaults, the legal entity and brand directories, and the store directory
        every channel row reports against.</p></div></div>
    {error && <ErrorNotice message={error} retry={() => { setError(''); void reload(); }} />}
    {notice && <div className="connection-notice" role="status"><CircleCheck size={18} />{notice}</div>}
    <datalist id="tz-options">{timezones.map(zone => <option key={zone} value={zone} />)}</datalist>
    {loading && !settings ? <p role="status" className="panel loading-panel">Loading account settings…</p>
      : settings && <>
        <AccountTabList active={tab} onSelect={setTab} />
        <div role="tabpanel" id={`acct-panel-${tab}`} aria-labelledby={`acct-tab-${tab}`}>
        {tab === 'tax' && <TaxTab stores={stores} write={write}
          disabled={settings.demo_mode || !canManage || !!busy} />}
        {tab === 'calc' && <CalcTab stores={stores} write={write}
          disabled={settings.demo_mode || !canCost || !!busy} />}
        {tab === 'retention' && <RetentionTab revision={settings.revision} months={settings.retention_months}
          write={write} disabled={settings.demo_mode || !canManage || !!busy} />}
        {tab === 'privacy' && <PrivacyTab workspace={workspace} tz={settings.timezone} write={write} fail={failure}
          disabled={settings.demo_mode || !canManage || !!busy} />}
        {tab === 'history' && <HistoryTab workspace={workspace} tz={settings.timezone} fail={failure} />}
        {tab === 'entity' && <>
        {(adding || editing) && canManage && <section className="panel connection-form" aria-labelledby="store-form-heading">
          <h2 id="store-form-heading">{editing ? `Edit ${editing.name}` : 'Add a store'}</h2>
          <form key={editing?.id ?? 'new'} onSubmit={saveStore}>
            <label>Store name<input name="name" required maxLength={120} defaultValue={editing?.name} disabled={disabled} /></label>
            <label>Channel<select name="channel" defaultValue={editing?.channel ?? 'amazon'} disabled={disabled}>
              {CHANNELS.map(channel => <option key={channel} value={channel}>{channel}</option>)}
            </select></label>
            <label>Market<input name="market" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9 _-]*"
              title="Market code, for example IN or GB" defaultValue={editing?.market} disabled={disabled} /></label>
            <label>Currency<input name="currency" required maxLength={3} pattern="[A-Z]{3}"
              title="Three-letter ISO code" defaultValue={editing?.currency} disabled={disabled} /></label>
            <label>Timezone<input name="timezone" list="tz-options" required maxLength={64}
              defaultValue={editing?.timezone ?? settings.timezone} disabled={disabled} /></label>
            <label>Period starts on day<input name="period_start_day" type="number" min={1} max={31} required
              defaultValue={editing?.period_start_day ?? settings.period_start_day} disabled={disabled} /></label>
            <label>Legal entity<select name="legal_entity_id"
              defaultValue={editing?.legal_entity_id ?? ''} disabled={disabled}>
              <option value="">None</option>
              {entryOptions(entities, editing?.legal_entity_id).map(entry =>
                <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </select></label>
            <label>Brand<select name="brand_id" defaultValue={editing?.brand_id ?? ''} disabled={disabled}>
              <option value="">None</option>
              {entryOptions(brands, editing?.brand_id).map(entry =>
                <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </select></label>
            <div className="inline-actions">
              <button className="primary-button" disabled={disabled}>
                {editing ? 'Save store' : 'Add store'}{editing ? null : <Plus size={15} />}</button>
              <button className="secondary-button" type="button"
                onClick={() => { setEditing(null); setAdding(false); }}>Cancel</button>
            </div>
            <p className="tiny">Currency and timezone belong to the store row itself; amounts are never
              converted in this directory.</p>
          </form>
        </section>}
        <section className="panel settings-panel" aria-labelledby="workspace-settings-heading">
          <h2 id="workspace-settings-heading"><Building2 size={19} />Workspace defaults</h2>
          <form key={settings.revision} onSubmit={saveSettings}>
            <label>Workspace name
              <input name="name" required maxLength={120} defaultValue={settings.name} disabled={disabled} /></label>
            <label>Reporting currency
              <input name="reporting_currency" required maxLength={3} pattern="[A-Z]{3}"
                title="Three-letter ISO code" defaultValue={settings.reporting_currency} disabled={disabled} /></label>
            <label>FX rate policy
              <select name="fx_policy" defaultValue={settings.fx_policy} disabled={disabled}>
                {(Object.keys(FX_LABELS) as WorkspaceSettings['fx_policy'][]).map(policy =>
                  <option key={policy} value={policy}>{FX_LABELS[policy]}</option>)}
              </select></label>
            <label>Default timezone
              <input name="timezone" list="tz-options" required maxLength={64}
                defaultValue={settings.timezone} disabled={disabled} /></label>
            <label>Period starts on day
              <input name="period_start_day" type="number" min={1} max={31} required
                defaultValue={settings.period_start_day} disabled={disabled} /></label>
            <label>Fiscal year starts in month
              <input name="fiscal_year_start_month" type="number" min={1} max={12} required
                defaultValue={settings.fiscal_year_start_month} disabled={disabled} /></label>
            <div className="inline-actions settings-link">
              <button className="primary-button" disabled={disabled}>Save settings <Save size={15} /></button>
            </div>
            <p className="tiny">Workspace defaults apply to Today, MTD and period boundaries until a
              store carries its own values. {settings.demo_mode && 'This demo workspace is read only.'}</p>
          </form>
        </section>
        {entrySection('legal-entities', 'Legal entities', Landmark, entities)}
        {entrySection('brands', 'Brands', Tag, brands)}
        <section className="panel settings-panel" aria-labelledby="stores-heading">
          <h2 id="stores-heading"><StoreIcon size={19} />Store directory</h2>
          {!stores.length ? <p className="tiny">No stores yet. Add the first store so channel rows have a home.</p>
            : <div className="table-scroll"><table><caption className="sr-only">Stores in this workspace</caption>
              <thead><tr><th scope="col">Store</th><th scope="col">Channel</th><th scope="col">Market</th>
                <th scope="col">Legal entity</th><th scope="col">Brand</th>
                <th scope="col">Currency</th><th scope="col">Timezone</th><th scope="col">Period starts</th>
                <th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
              <tbody>{stores.map(store => <tr key={store.id}>
                <td><strong>{store.name}</strong></td>
                <td>{store.channel}</td><td>{store.market}</td>
                <td>{lookup(entities, store.legal_entity_id)}</td>
                <td>{lookup(brands, store.brand_id)}</td>
                <td>{store.currency}</td>
                <td>{store.timezone}</td><td>Day {store.period_start_day}</td>
                <td><span className="outline-badge">{store.active ? 'active' : 'archived'}</span></td>
                <td><div className="inline-actions">
                  <button className="text-button" disabled={disabled} onClick={() => {
                    setEditing(store); setAdding(false);
                  }}>Edit</button>
                  <button className="text-button" disabled={disabled}
                    onClick={() => void toggleActive(store)}>
                    {store.active ? 'Archive' : 'Reactivate'}</button>
                </div></td></tr>)}</tbody></table></div>}
          {canManage && !adding && !editing && <div className="inline-actions settings-link">
            <button className="secondary-button" disabled={!!busy}
              onClick={() => { setAdding(true); setEditing(null); }}>
              <Plus size={15} />Add store</button></div>}
        </section>
        <div className="info-note"><TriangleAlert size={18} /><span>Stores and directory entries are
          evidence: archive with active status instead of deleting. Warehouses arrive with the
          inventory slice of the entity model.</span></div>
        <p className="tiny">The Marketplaces tab arrives with the marketplace master (WP-38).</p>
        </>}
        </div>
      </>}
  </>;
}
