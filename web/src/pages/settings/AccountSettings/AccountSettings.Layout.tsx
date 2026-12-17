import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Plus, Save } from 'lucide-react';
import { api, ApiError } from '../../../services/http';
import { Badge, Button, Input, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { Tabs } from '../../../components/molecules/Tabs';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import {
  ACCOUNT_TABS, CalcTab, HistoryTab, PrivacyTab, RetentionTab, TaxTab, type AccountTab, type Write,
} from './Parts/AccountTabs';
import { PeriodsTab } from './Parts/PeriodsTab';
import type {
  AccountSettingsProps, DirectoryEntry, DirectoryStore, EntryKind, WorkspaceSettings,
} from './AccountSettings.Types';

/* SCR-101 Account settings (REQ-008, REQ-040, REQ-160, REQ-174 periods): workspace defaults, legal entity and brand
   directories, the store directory, and the Tax / Calculation logic / Retention / Privacy / History tabs.
   Every write carries the row revision; a 409 reloads the latest values. */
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
const status = (active: boolean) => <Badge tone={active ? 'success' : 'neutral'} label={active ? 'Active' : 'Archived'} />;

export function AccountSettings({ workspace, csrf, grants, preview, onSessionExpired }: AccountSettingsProps) {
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
  const canClose = granted('finance.period.close');
  const canReopen = granted('finance.period.reopen');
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

  const rowActions = (onEdit: () => void, onToggle: () => void, active: boolean) => <div className="flex flex-wrap gap-1">
    <Button variant="ghost" disabled={disabled} onClick={onEdit}>Edit</Button>
    <Button variant="ghost" disabled={disabled} onClick={onToggle}>{active ? 'Archive' : 'Reactivate'}</Button>
  </div>;

  function entrySection(kind: EntryKind, label: string, entries: DirectoryEntry[]) {
    const editingNow = editingEntry?.kind === kind ? editingEntry.entry : null;
    const columns: DataColumn<DirectoryEntry>[] = [
      { key: 'name', header: 'Name', rowHeader: true, cell: entry => <Text weight="medium">{entry.name}</Text> },
      ...(kind === 'legal-entities' ? [{ key: 'country', header: 'Country', cell: (entry: DirectoryEntry) => entry.country }] : []),
      { key: 'status', header: 'Status', cell: entry => status(entry.active) },
      { key: 'actions', header: 'Actions', cell: entry => rowActions(
        () => { setEditingEntry({ kind, entry }); setAddingEntry(null); },
        () => void toggleEntry(kind, entry), entry.active) },
    ];
    return <Panel title={label} flush actions={canManage && !addingEntry && !editingEntry && <Button variant="secondary"
      disabled={!!busy} icon={<Plus size={16} aria-hidden="true" />}
      onClick={() => { setAddingEntry(kind); setEditingEntry(null); }}>
      Add {kind === 'legal-entities' ? 'legal entity' : 'brand'}</Button>}>
      {(addingEntry === kind || editingNow) && canManage &&
        <form key={editingNow?.id ?? `${kind}-new`} className="flex flex-wrap items-end gap-3 px-4 pb-4 sm:px-5"
          aria-label={editingNow ? `Edit ${editingNow.name}` : `Add ${kind === 'legal-entities' ? 'legal entity' : 'brand'}`}
          onSubmit={event => void saveEntry(kind, event)}>
          <Field label="Name" className="w-full max-w-sm">{p => <Input {...p} name="name" required maxLength={120}
            defaultValue={editingNow?.name} disabled={disabled} />}</Field>
          {kind === 'legal-entities' && <Field label="Country" className="w-full max-w-xs">{p =>
            <Input {...p} name="country" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9 _-]*"
              title="Country code, for example IN" defaultValue={editingNow?.country} disabled={disabled} />}</Field>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={disabled} icon={editingNow ? undefined : <Plus size={16} aria-hidden="true" />}>
              {editingNow ? 'Save' : 'Add'}</Button>
            <Button variant="secondary" onClick={() => { setEditingEntry(null); setAddingEntry(null); }}>Cancel</Button>
          </div>
        </form>}
      <DataTable caption={`${label} in this workspace`} columns={columns} rows={entries} rowKey={entry => entry.id}
        empty={{ title: `No ${label.toLowerCase()} yet` }} />
    </Panel>;
  }

  if (preview) {
    return <EmptyState title="Sign in to view account settings"
      detail="Preview shows the interface only and cannot read workspace configuration." />;
  }

  const storeColumns: DataColumn<DirectoryStore>[] = [
    { key: 'name', header: 'Store', rowHeader: true, cell: store => <Text weight="medium">{store.name}</Text> },
    { key: 'channel', header: 'Channel', cell: store => store.channel },
    { key: 'market', header: 'Market', cell: store => store.market },
    { key: 'entity', header: 'Legal entity', cell: store => lookup(entities, store.legal_entity_id) },
    { key: 'brand', header: 'Brand', cell: store => lookup(brands, store.brand_id) },
    { key: 'currency', header: 'Currency', cell: store => store.currency },
    { key: 'timezone', header: 'Timezone', cell: store => store.timezone },
    { key: 'period', header: 'Period starts', cell: store => `Day ${store.period_start_day}` },
    { key: 'status', header: 'Status', cell: store => status(store.active) },
    { key: 'actions', header: 'Actions', cell: store => rowActions(
      () => { setEditing(store); setAdding(false); }, () => void toggleActive(store), store.active) },
  ];

  return <div className="flex flex-col gap-4">
    <div className="flex flex-col gap-1">
      <h2 className="m-0"><Text size="lg" weight="medium">Entities, currency and stores</Text></h2>
      <Text as="p" tone="muted">Workspace defaults, the legal entity and brand directories, and the store directory
        every channel row reports against.</Text>
    </div>
    {error && <ErrorState message={error} retry={() => { setError(''); void reload(); }} />}
    {notice && <Notice tone="success">{notice}</Notice>}
    <datalist id="tz-options">{timezones.map(zone => <option key={zone} value={zone} />)}</datalist>
    {loading && !settings ? <div role="status"><Text tone="muted">Loading account settings…</Text></div>
      : settings && <>
        <Tabs label="Account settings sections" tabs={ACCOUNT_TABS} active={tab} onSelect={setTab} idPrefix="acct" />
        <div role="tabpanel" id={`acct-panel-${tab}`} aria-labelledby={`acct-tab-${tab}`} className="flex flex-col gap-4">
          {tab === 'tax' && <TaxTab stores={stores} write={write}
            disabled={settings.demo_mode || !canManage || !!busy} />}
          {tab === 'calc' && <CalcTab stores={stores} write={write}
            disabled={settings.demo_mode || !canCost || !!busy} />}
          {tab === 'periods' && <PeriodsTab workspace={workspace} tz={settings.timezone} stores={stores} write={write} fail={failure}
            canClose={canClose} canReopen={canReopen} disabled={settings.demo_mode || !!busy} />}
          {tab === 'retention' && <RetentionTab revision={settings.revision} months={settings.retention_months}
            write={write} disabled={settings.demo_mode || !canManage || !!busy} />}
          {tab === 'privacy' && <PrivacyTab workspace={workspace} tz={settings.timezone} write={write} fail={failure}
            disabled={settings.demo_mode || !canManage || !!busy} />}
          {tab === 'history' && <HistoryTab workspace={workspace} tz={settings.timezone} fail={failure} />}
          {tab === 'entity' && <>
            {(adding || editing) && canManage && <Panel key={editing?.id ?? 'new'} title={editing ? `Edit ${editing.name}` : 'Add a store'}
              onSubmit={saveStore} footer="Currency and timezone belong to the store row itself; amounts are never
                converted in this directory.">
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Field label="Store name">{p => <Input {...p} name="name" required maxLength={120}
                  defaultValue={editing?.name} disabled={disabled} />}</Field>
                <Field label="Channel">{p => <Select {...p} name="channel" defaultValue={editing?.channel ?? 'amazon'}
                  disabled={disabled}>{CHANNELS.map(channel => <option key={channel} value={channel}>{channel}</option>)}
                </Select>}</Field>
                <Field label="Market">{p => <Input {...p} name="market" required maxLength={64}
                  pattern="[A-Za-z0-9][A-Za-z0-9 _-]*" title="Market code, for example IN or GB"
                  defaultValue={editing?.market} disabled={disabled} />}</Field>
                <Field label="Currency">{p => <Input {...p} name="currency" required maxLength={3} pattern="[A-Z]{3}"
                  title="Three-letter ISO code" defaultValue={editing?.currency} disabled={disabled} />}</Field>
                <Field label="Timezone">{p => <Input {...p} name="timezone" list="tz-options" required maxLength={64}
                  defaultValue={editing?.timezone ?? settings.timezone} disabled={disabled} />}</Field>
                <Field label="Period starts on day">{p => <Input {...p} name="period_start_day" type="number" min={1}
                  max={31} required defaultValue={editing?.period_start_day ?? settings.period_start_day}
                  disabled={disabled} />}</Field>
                <Field label="Legal entity">{p => <Select {...p} name="legal_entity_id"
                  defaultValue={editing?.legal_entity_id ?? ''} disabled={disabled}>
                  <option value="">None</option>
                  {entryOptions(entities, editing?.legal_entity_id).map(entry =>
                    <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                </Select>}</Field>
                <Field label="Brand">{p => <Select {...p} name="brand_id" defaultValue={editing?.brand_id ?? ''}
                  disabled={disabled}>
                  <option value="">None</option>
                  {entryOptions(brands, editing?.brand_id).map(entry =>
                    <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                </Select>}</Field>
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button type="submit" disabled={disabled} icon={editing ? undefined : <Plus size={16} aria-hidden="true" />}>
                  {editing ? 'Save store' : 'Add store'}</Button>
                <Button variant="secondary" onClick={() => { setEditing(null); setAdding(false); }}>Cancel</Button>
              </div>
            </Panel>}
            <Panel key={settings.revision} title="Workspace defaults" onSubmit={saveSettings}
              footer={<>Workspace defaults apply to Today, MTD and period boundaries until a store carries its own
                values. {settings.demo_mode && 'This demo workspace is read only.'}</>}>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <Field label="Workspace name">{p => <Input {...p} name="name" required maxLength={120}
                  defaultValue={settings.name} disabled={disabled} />}</Field>
                <Field label="Reporting currency">{p => <Input {...p} name="reporting_currency" required maxLength={3}
                  pattern="[A-Z]{3}" title="Three-letter ISO code" defaultValue={settings.reporting_currency}
                  disabled={disabled} />}</Field>
                <Field label="FX rate policy">{p => <Select {...p} name="fx_policy" defaultValue={settings.fx_policy}
                  disabled={disabled}>
                  {(Object.keys(FX_LABELS) as WorkspaceSettings['fx_policy'][]).map(policy =>
                    <option key={policy} value={policy}>{FX_LABELS[policy]}</option>)}
                </Select>}</Field>
                <Field label="Default timezone">{p => <Input {...p} name="timezone" list="tz-options" required
                  maxLength={64} defaultValue={settings.timezone} disabled={disabled} />}</Field>
                <Field label="Period starts on day">{p => <Input {...p} name="period_start_day" type="number" min={1}
                  max={31} required defaultValue={settings.period_start_day} disabled={disabled} />}</Field>
                <Field label="Fiscal year starts in month">{p => <Input {...p} name="fiscal_year_start_month"
                  type="number" min={1} max={12} required defaultValue={settings.fiscal_year_start_month}
                  disabled={disabled} />}</Field>
              </div>
              <div className="mt-4">
                <Button type="submit" disabled={disabled} icon={<Save size={16} aria-hidden="true" />}>Save settings</Button>
              </div>
            </Panel>
            {entrySection('legal-entities', 'Legal entities', entities)}
            {entrySection('brands', 'Brands', brands)}
            <Panel title="Store directory" flush actions={canManage && !adding && !editing && <Button variant="secondary"
              disabled={!!busy} icon={<Plus size={16} aria-hidden="true" />}
              onClick={() => { setAdding(true); setEditing(null); }}>Add store</Button>}>
              <DataTable caption="Stores in this workspace" columns={storeColumns} rows={stores} rowKey={store => store.id}
                empty={{ title: 'No stores yet', detail: 'Add the first store so channel rows have a home.' }} />
            </Panel>
            <Notice tone="warning">Stores and directory entries are evidence: archive with active status instead of
              deleting. Warehouses arrive with the inventory slice of the entity model.</Notice>
            <Text as="p" size="xs" tone="muted">The Marketplaces tab arrives with the marketplace master (WP-38).</Text>
          </>}
        </div>
      </>}
  </div>;
}
