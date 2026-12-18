import { useState } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Input, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { Kind, LocationsReply, ScreenProps, SeenLocation, Warehouse } from './Warehouses.Types';

/* Warehouses & locations (WP-15, tab of SCR-064). Every location seen in Shopify or a stock feed
   maps to one warehouse, or is marked "not stock", so shared stock counts once (CALC-092).
   Each warehouse counts stock from one source only: Shopify or a stock feed. */
const KINDS: Record<Kind, string> = { factory: 'Own factory', store: 'Own warehouse', '3pl': '3PL',
  fba: 'Amazon FBA', wfs: 'Walmart WFS', other: 'Other' };
const SOURCE = { shopify_location: 'Shopify', '3pl_file': 'Stock feed' } as const;
const NOT_STOCK = 'not-stock';

export function Warehouses(p: ScreenProps) {
  const data = useApiGet<LocationsReply>(p.preview || !p.workspace ? null : '/inventory/locations', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, data.retry);
  const [draft, setDraft] = useState({ code: '', name: '', kind: '3pl' as Kind });
  if (p.preview) return <Panel title="Warehouses & locations"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to manage warehouses" /></Panel>;
  const warehouses = data.data?.warehouses ?? [];
  const locations = data.data?.locations ?? [];
  const unmapped = locations.filter(l => !l.mapped).length;

  const map = (l: SeenLocation, value: string) => void run(() => send('PUT', '/inventory/locations', p.workspace, p.csrf,
    { source: l.source, location: l.location, warehouse_id: value === NOT_STOCK ? null : value, revision: l.revision }));
  const locationColumns: DataColumn<SeenLocation>[] = [
    { key: 'location', header: 'Location', rowHeader: true, cell: l => l.location },
    { key: 'source', header: 'Seen in', cell: l => SOURCE[l.source] },
    { key: 'status', header: 'Status', cell: l => (!l.mapped ? <Badge tone="warning" label="Not mapped" />
      : l.warehouse_id ? <Badge tone="success" label="Counts as stock" /> : <Badge tone="neutral" label="Not stock" />) },
    { key: 'warehouse', header: 'Warehouse', cell: l => <Select aria-label={`Warehouse for ${l.location}`} disabled={busy || p.readOnly}
      value={l.mapped ? l.warehouse_id ?? NOT_STOCK : ''} onChange={e => map(l, e.target.value)}>
      {!l.mapped && <option value="" disabled>Choose…</option>}
      {warehouses.map(w => <option key={w.id} value={w.id}>{w.name} ({w.code})</option>)}
      <option value={NOT_STOCK}>Not stock (ignore)</option></Select> },
  ];
  const warehouseColumns: DataColumn<Warehouse>[] = [
    { key: 'name', header: 'Warehouse', rowHeader: true, cell: w => <>{w.name}<Text block tone="muted" size="xs">{w.code}</Text></> },
    { key: 'kind', header: 'Kind', cell: w => KINDS[w.kind] },
    { key: 'locations', header: 'Locations', cell: w => w.locations.join(', ') || '—' },
    { key: 'source', header: 'Stock counted from', cell: w => <Select aria-label={`Stock source for ${w.name}`} disabled={busy || p.readOnly}
      value={w.stock_source ?? ''} onChange={e => void run(() => send('PATCH', `/inventory/warehouses/${w.id}`, p.workspace, p.csrf,
        { revision: w.revision, stock_source: e.target.value || null }))}>
      <option value="">Automatic (now: {w.counts_from === 'feed' ? 'stock feed' : 'Shopify'})</option>
      <option value="shopify">Shopify only</option><option value="feed">Stock feed only</option></Select> },
  ];

  return <div className="flex flex-col gap-4">
    {p.readOnly && <Notice tone="warning">Read only: this workspace is a demo or your role cannot change inventory</Notice>}
    {(error || data.error) && <ErrorState message={error || data.error!} retry={data.error ? data.retry : undefined} />}
    <Panel title="Locations" flush
      description={unmapped ? `${unmapped} location${unmapped === 1 ? '' : 's'} not mapped. Their stock is not counted until you choose a warehouse or mark them not stock.` : undefined}
      footer="Several locations may share one warehouse; their stock is added together. Shopify locations update on the next sync after mapping.">
      {(data.data || !data.error) && <DataTable caption="Seen locations" columns={locationColumns} rows={locations}
        rowKey={l => `${l.source}:${l.location}`} loading={data.loading && !data.data}
        empty={{ title: 'No locations yet', detail: 'Locations appear after a Shopify sync or a stock feed check' }} />}
    </Panel>
    <Panel title="Warehouses" flush
      footer="Automatic: a warehouse counts from a stock feed when an active feed's location maps to it, otherwise from Shopify. Never both.">
      {(data.data || !data.error) && <DataTable caption="Warehouses" columns={warehouseColumns} rows={warehouses} rowKey={w => w.id}
        loading={data.loading && !data.data} empty={{ title: 'No warehouses', detail: 'Add the places where you hold stock' }} />}
      {!p.readOnly && <form aria-label="Add warehouse" className="grid items-start gap-4 p-4 sm:grid-cols-3 sm:p-5" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/inventory/warehouses', p.workspace, p.csrf, draft)).then(ok => { if (ok) setDraft({ code: '', name: '', kind: '3pl' }); }); }}>
        <Field label="Code" hint="Capitals, digits and dashes">{c => <Input {...c} required pattern="[A-Z0-9][A-Z0-9\-]{1,39}" maxLength={40}
          value={draft.code} onChange={e => setDraft({ ...draft, code: e.target.value.toUpperCase() })} />}</Field>
        <Field label="Name">{c => <Input {...c} required maxLength={120} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} />}</Field>
        <Field label="Kind">{c => <Select {...c} value={draft.kind} onChange={e => setDraft({ ...draft, kind: e.target.value as Kind })}>
          {Object.entries(KINDS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}</Select>}</Field>
        {/* own row: the Code hint would push a button beside it off the input line */}
        <div className="sm:col-span-3"><Button type="submit" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add warehouse</Button></div>
      </form>}
    </Panel>
  </div>;
}
