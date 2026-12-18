import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ArrowRight, CalendarClock, Link2, Pause, Plus, RefreshCw, Unplug } from 'lucide-react';
import { api, ApiError } from '../../../services/http';
import { Badge, Button, Input, Select, Text, When } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { EmptyState, ErrorState } from '../../../components/templates';
import { ShopifyReporting } from './Parts/ShopifyReporting';
import type { ChannelsProps, Connection, ConnectionAction, Job, Store } from './Channels.Types';

/* Stores & data sources (SCR-100, WP-12): Shopify connections, sync now, the background worker's
   job status and schedule. Read-only integration; credentials are set up in a terminal and never shown. */
const ACTIVE = ['queued', 'running'];
const QUEUED_HINT_MS = 2 * 60 * 1000;
const WORKER_STATE: Record<string, string> = {
  queued: 'Queued — the background worker will start it shortly',
  running: 'Running in the background — you can leave this page',
  retrying: 'Failed; the worker will retry it automatically',
  dead: 'Stopped after its automatic retries — check the connection, then Sync now',
};

/** An API code such as SHOPIFY_UNAVAILABLE as sentence-case words. */
const words = (code: string) => code.replaceAll('_', ' ').toLowerCase().replace(/^./, c => c.toUpperCase());

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex flex-col"><dt><Text size="xs" tone="muted">{label}</Text></dt><dd className="m-0"><Text>{children}</Text></dd></div>;
}

export function Channels({ workspace, csrf, grants, preview, onSessionExpired }: ChannelsProps) {
  const [connections, setConnections] = useState<Connection[]>([]);
  const [jobs, setJobs] = useState<Record<string, Job[]>>({});
  const [demo, setDemo] = useState(false);
  const [error, setError] = useState('');
  const [pollError, setPollError] = useState(false);  // cleared by the next good poll
  const [loading, setLoading] = useState(!preview);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [adding, setAdding] = useState(false);
  const [disconnecting, setDisconnecting] = useState('');
  const [stores, setStores] = useState<Store[]>([]);
  const priorJobs = useRef<Record<string, string>>({});
  const canManage = grants.some(g => ['*', 'connectors.manage'].includes(g.function_code) && g.product_scope === '*');
  const headers = { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf };

  const reload = useCallback(async (signal?: AbortSignal) => {
    if (preview || !canManage) { setLoading(false); return; }
    try {
      const result = await api<{ connections: Connection[]; demo_mode: boolean }>('/connectors/shopify', {
        headers: { 'X-Workspace-Id': workspace }, signal,
      });
      if (signal?.aborted) return;
      setConnections(result.connections); setDemo(result.demo_mode);
      const directory = await api<{ stores: Store[] }>('/stores', { headers: { 'X-Workspace-Id': workspace }, signal });
      if (!signal?.aborted) setStores(directory.stores);
    } catch (err) {
      if (signal?.aborted) return;
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Could not load connections.');
    } finally { if (!signal?.aborted) setLoading(false); }
  }, [workspace, preview, canManage, onSessionExpired]);

  useEffect(() => {
    const abort = new AbortController();
    void reload(abort.signal);
    return () => abort.abort();
  }, [reload]);

  useEffect(() => {
    if (preview || !connections.length) return;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      const results = await Promise.allSettled(connections.map(async c => {
        const data = await api<{ jobs: Job[] }>(`/connectors/shopify/${c.id}/jobs`, {
          headers: { 'X-Workspace-Id': workspace }, signal: abort.signal,
        });
        return [c.id, data.jobs] as const;
      }));
      if (abort.signal.aborted) return;
      const next: Record<string, Job[]> = {};
      let failed = false;
      for (const result of results) {
        if (result.status === 'fulfilled') next[result.value[0]] = result.value[1];
        else if (result.reason instanceof ApiError && result.reason.status === 401) { onSessionExpired(); return; }
        else failed = true;
      }
      setPollError(failed);  // a blip (e.g. the API restarting) clears itself on the next poll
      setJobs(next);
      let completed = false, active = false;
      for (const [id, records] of Object.entries(next)) {
        const state = records[0]?.state ?? '';
        if (ACTIVE.includes(priorJobs.current[id]) && !ACTIVE.includes(state)) completed = true;
        if (ACTIVE.includes(state)) active = true;
        priorJobs.current[id] = state;
      }
      if (completed) void reload();
      // Idle stores are not polled; Sync now / Refresh reload the connections, which restarts this effect.
      if (active || failed) timer = setTimeout(() => void poll(), 5000);  // a failed poll retries
    }
    void poll();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [connections, workspace, preview, onSessionExpired, reload]);

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget, values = new FormData(form);
    setBusy('new'); setError(''); setNotice('');
    try {
      await api('/connectors/shopify', { method: 'POST', headers, body: JSON.stringify({
        shop_domain: String(values.get('domain')).trim().toLowerCase(),
        country: String(values.get('country')).trim().toUpperCase(), auth_mode: values.get('auth_mode'),
      }) });
      form.reset(); setAdding(false); setNotice('Store saved. Run its credential setup command, then verify the connection.');
      await reload();
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not add the store.'); }
    finally { setBusy(''); }
  }

  async function action(c: Connection, name: ConnectionAction) {
    if (busy) return;
    setBusy(`${c.id}:${name}`); setError(''); setNotice('');
    try {
      if (name === 'check' || name === 'sync') {
        const result = await api<{ runner?: 'inline' | 'worker' }>(`/connectors/shopify/${c.id}/${name}`, { method: 'POST', headers, timeoutMs: 60000 });
        setNotice(name === 'check' ? 'Shopify access verified. You can now run a sync.'
          : result?.runner === 'worker' ? 'Sync queued for the background worker. Progress appears on this store card.'
          : 'Sync queued. Progress appears on this store card.');
      } else {
        await api(`/connectors/shopify/${c.id}/state`, { method: 'POST', headers,
          body: JSON.stringify({ status: name, revision: c.revision }) });
        setNotice(name === 'disconnected' ? 'Local credentials removed and sync disabled. To revoke access at Shopify, uninstall the dedicated app.' : 'Connection status updated.');
      }
      await reload();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Connection action failed.');
    } finally { setBusy(''); }
  }

  const disabled = preview || demo || !!busy;
  function card(c: Connection) {
    const job = jobs[c.id]?.[0];
    const running = !!job && ACTIVE.includes(job.state);
    const worker = c.sync_runner === 'worker';
    const stuck = worker && job?.state === 'queued' && Date.now() - Date.parse(job.queued_at) > QUEUED_HINT_MS;
    const trigger = worker && job?.trigger ? (job.trigger === 'schedule' ? ' (Scheduled)' : ' (Manual)') : '';
    const tz = c.timezone ?? 'UTC';
    const stopped = c.status === 'paused' || c.status === 'disconnected';
    return <Panel key={c.id} title={c.shop_name || c.shop_domain} description={c.shop_domain}
      actions={<Badge tone={c.status === 'connected' ? 'success' : 'warning'} label={words(c.status)} />}>
      <div className="flex flex-col gap-4">
        <dl className="m-0 grid gap-3 sm:grid-cols-2">
          <Detail label="Country / currency">{c.country} / {c.currency ?? 'Not verified'}</Detail>
          <Detail label="Timezone">{c.timezone ?? 'Not verified'}</Detail>
          <Detail label="Last complete sync"><When value={c.last_success_at} tz={tz} /></Detail>
          <Detail label="Payment fees">{c.payment_fees === 'synced' ? 'Actual Shopify Payments fees'
            : c.payment_fees === 'not_activated' ? 'Shopify Payments not active: fees are estimated'
              : c.payment_fees === 'scope_missing' ? 'Estimated: grant read_shopify_payments_accounts for actual fees' : '—'}</Detail>
          <Detail label="Order window">{c.normalized_at ? 'Since the last sync (by update time)' : 'Last 60 days on the first sync'}</Detail>
          <Detail label="Authentication">{c.auth_mode === 'client_credentials' ? 'Client credentials' : 'Offline token'}</Detail>
        </dl>
        <div className="flex flex-col gap-1">
          <Text weight="medium">Backend credential setup</Text>
          <code className="overflow-x-auto"><Text mono>uv run python scripts/setup_shopify_credentials.py {c.id}</Text></code>
          <Text size="xs" tone="muted">Run from the project root. Inputs are hidden and saved encrypted locally.</Text>
        </div>
        {c.last_error && <Notice tone="danger">Connection issue: {c.last_error}</Notice>}
        {worker && <Text as="p" size="xs" tone="muted"><CalendarClock size={16} className="mr-1 inline align-middle" aria-hidden="true" />{c.next_sync_at
          ? <>Automatic sync: {c.sync_interval_hours ? `every ${c.sync_interval_hours} hours · ` : ''}next <When value={c.next_sync_at} tz={tz} /></>
          : 'Automatic sync starts after your first manual sync'}</Text>}
        {job && <Notice tone={job.error_code ? 'warning' : 'info'}>
          <Text block weight="medium">Latest sync{trigger}: {worker ? WORKER_STATE[job.state] ?? job.state : job.state}</Text>
          <Text block size="xs" tone="muted">{job.produced_raw_count} new or changed raw records{job.params.stream ? ` · ${job.params.stream}` : ''}</Text>
          {job.error_code && <Text block size="xs" tone="muted">{words(job.error_code)} · Existing imported records are retained.</Text>}
          {job.state === 'retrying' && job.next_retry_at && <Text block size="xs" tone="muted">
            Retry {(job.attempt ?? 0) + 1} at <When value={job.next_retry_at} tz={tz} />. Sync now retries at once.</Text>}
          {stuck && <Text block size="xs" tone="muted">Is the worker running? See Stores &amp; data sources help.</Text>}
        </Notice>}
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={disabled || running || stopped} loading={busy === `${c.id}:check`}
            icon={<Link2 size={16} aria-hidden="true" />} onClick={() => void action(c, 'check')}>Verify connection</Button>
          <Button disabled={disabled || running || c.status !== 'connected'} loading={busy === `${c.id}:sync`}
            icon={<RefreshCw size={16} aria-hidden="true" />}
            onClick={() => void action(c, 'sync')}>{running ? 'Sync in progress' : 'Sync now'}</Button>
          <Button variant="ghost" disabled={disabled} icon={<Pause size={16} aria-hidden="true" />}
            onClick={() => void action(c, stopped ? 'pending_auth' : 'paused')}>{stopped ? 'Re-enable' : 'Pause'}</Button>
          {disconnecting === c.id ? <span className="flex flex-wrap gap-2">
            <Button variant="danger" disabled={disabled} icon={<Unplug size={16} aria-hidden="true" />}
              onClick={() => { setDisconnecting(''); void action(c, 'disconnected'); }}>Confirm disconnect</Button>
            <Button variant="ghost" onClick={() => setDisconnecting('')}>Keep connected</Button></span>
            : <Button variant="ghost" disabled={disabled || c.status === 'disconnected'} icon={<Unplug size={16} aria-hidden="true" />}
              onClick={() => setDisconnecting(c.id)}>Disconnect locally</Button>}
        </div>
        <ShopifyReporting c={c} workspace={workspace} csrf={csrf} stores={stores} disabled={disabled} onChanged={() => void reload()} onSessionExpired={onSessionExpired} />
      </div>
    </Panel>;
  }

  return <div className="flex flex-col gap-4">
    <Panel title="Shopify connections" description="Each store has its own access, currency, timezone and sync history"
      actions={<Button disabled={disabled || !canManage} aria-expanded={adding} icon={<Plus size={16} aria-hidden="true" />} onClick={() => setAdding(!adding)}>Add store</Button>}>
      <Notice tone="info"><Text weight="medium">Read-only integration</Text> · No customer names, emails or addresses imported</Notice>
    </Panel>
    {error && <ErrorState message={error} retry={() => { setError(''); void reload(); }} />}
    {pollError && !error && <ErrorState message="Sync status could not be refreshed. Check the API and reload connections."
      retry={() => { setPollError(false); void reload(); }} />}
    {notice && <Notice tone="success">{notice}</Notice>}
    {preview ? <EmptyState title="Connect your stores after signing in" detail="You can add all five stores here. Preview does not access Shopify or save connections." />
      : !canManage ? <EmptyState title="Connection management access required" detail="Choose your local integration workspace, or ask your administrator for connectors.manage access." />
      : <>{demo && <Notice tone="warning">This demo workspace is read only. Run the local integration workspace setup command, refresh, and choose that workspace.</Notice>}
        {adding && <Panel title="Add a Shopify store" onSubmit={add}
          footer="Client credentials require an app installed on a store in the same organization. For other merchants, obtain an offline token through approved OAuth installation. Secrets are configured in your terminal.">
          <div className="flex max-w-3xl flex-col gap-4">
            <Field label="Store domain">{f => <Input {...f} name="domain" placeholder="store-name.myshopify.com" required maxLength={80} pattern="[A-Za-z0-9-]+\.myshopify\.com" />}</Field>
            <Field label="Store country (two-letter code)">{f => <Input {...f} name="country" placeholder="IN, GB, US, FR, DE…" pattern="[A-Za-z]{2}" maxLength={2} required />}</Field>
            <Field label="Authentication method">{f => <Select {...f} name="auth_mode" required defaultValue="">
              <option value="" disabled>Choose an authentication method</option>
              <option value="client_credentials">App and store in the same Shopify organization</option>
              <option value="offline_token">Installed app with an offline Admin API token</option></Select>}</Field>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={disabled}>Save store <ArrowRight size={16} aria-hidden="true" /></Button>
              <Button variant="secondary" onClick={() => setAdding(false)}>Cancel</Button>
            </div>
          </div>
        </Panel>}
        {loading ? <p role="status" className="m-0"><Text tone="muted">Loading connections…</Text></p>
          : !connections.length ? <EmptyState title="Add your first Shopify store" detail="Install a dedicated app with read_orders, read_products, read_inventory and read_locations permissions, then add its store domain here." />
          : <div className="grid gap-4 xl:grid-cols-2">{connections.map(card)}</div>}
      </>}
    <Notice tone="info">Syncs import products, variants, inventory, orders, taxes, discounts, shipping and refunds, and bring them into the reports once a store is linked. Not yet: orders older than 60 days (needs Shopify's read_all_orders approval), Shopify Payments payouts and actual gateway fees, sales channel / draft-order detection and ship-to regions. {connections.some(c => c.sync_runner === 'worker') ? 'Webhooks mark a store as due; the background worker runs scheduled and manual syncs.' : 'Webhooks mark a store as due; syncs still start here until the background scheduler exists.'}</Notice>
    {!preview && canManage && <div><Button variant="ghost" onClick={() => void reload()} disabled={!!busy} icon={<RefreshCw size={16} aria-hidden="true" />}>Refresh connections</Button></div>}
  </div>;
}
