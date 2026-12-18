import { useState, type FormEvent } from 'react';
import { Upload } from 'lucide-react';
import { ApiError } from '../../../services/http';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { type MoneyValue } from '../../../services/profit';
import { Badge, type BadgeTone, Button, Input, MoneyText, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { ErrorState } from '../../../components/templates';
import type { Charge, CourierActualsProps, ImportResult, Queue } from './Courier.Types';

/* CON-32 courier / 3PL actual charges on SCR-033 (F-D16 CONDITIONAL, CALC-105). The canonical
   CSV is read in the browser and sent as text; consignee columns are dropped by the server
   before anything is stored. Matched charges replace the profile estimate of their order;
   unmatched ones stay in totals on the upload store until matched by hand. */

const MAX_BYTES = 10 * 1024 * 1024;
const STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  matched: { label: 'Matched', tone: 'success' }, manual: { label: 'Matched by hand', tone: 'success' },
  unmatched: { label: 'Unmatched', tone: 'warning' }, ambiguous: { label: 'Ambiguous', tone: 'warning' },
  disputed: { label: 'Disputed', tone: 'danger' }, ignored: { label: 'Ignored', tone: 'neutral' },
};
const CHARGE_KEYS = ['forward_charge', 'return_charge', 'cod_charge', 'rto_charge', 'other_charge'] as const;
const charges = (c: Charge): MoneyValue[] => CHARGE_KEYS.map(k => c[k]).filter(m => m.amount !== '0.0000');

export function CourierActuals({ workspace, csrf, preview, readOnly, onSessionExpired, stores, onImported }: CourierActualsProps) {
  const status = useApiGet<{ enabled: boolean }>(preview || !workspace ? null : '/courier/status', workspace, onSessionExpired);
  const enabled = !!status.data?.enabled;
  const queue = useApiGet<Queue>(enabled ? '/courier/charges?match_status=open' : null, workspace, onSessionExpired);
  const [storeId, setStoreId] = useState('');
  const [provider, setProvider] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [refs, setRefs] = useState<Record<string, string>>({});
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // ponytail: not useRunner, which does not reload the queue on 409.
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await action(); queue.retry(); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The change could not be saved.');
      if (err instanceof ApiError && err.status === 409) queue.retry();
    } finally { setBusy(false); }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    if (file.size > MAX_BYTES) { setError('The file is larger than 10 MB.'); return; }
    void run(async () => {
      const content = await file.text();
      setResult(await send<ImportResult>('POST', '/courier/imports', workspace, csrf,
        { store_id: storeId || stores[0]?.id, provider_code: provider, file_name: file.name, content }));
      onImported?.();
    });
  }
  const patch = (c: Charge, body: Record<string, string>) =>
    void run(() => send('PATCH', `/courier/charges/${c.id}`, workspace, csrf, { revision: c.revision, ...body }));

  if (status.error) return <ErrorState message={status.error} retry={status.retry} />;
  if (preview || !status.data) return null;
  if (!enabled) return <Panel title="Courier invoices" description={<>Importing actual courier and 3PL charges is switched
    off until the provider file layouts are confirmed. Shipping and return costs use the profiles above, labelled as estimates.</>} />;

  const columns: DataColumn<Charge>[] = [
    { key: 'invoice', header: 'Invoice', rowHeader: true, cell: c => <span className="flex flex-col">
      <Text>{c.invoice_no}</Text><Text tone="muted" size="xs">{c.invoice_date}</Text></span> },
    { key: 'ref', header: 'AWB / reference', cell: c => <span className="flex flex-col">
      <Text>{c.awb ?? '—'}</Text><Text tone="muted" size="xs">{c.order_ref ?? '—'}</Text></span> },
    { key: 'charges', header: 'Charges', align: 'right', cell: c => (charges(c).length ? <span className="flex flex-col items-end">
      {charges(c).map((m, i) => <MoneyText key={i} value={m} />)}</span> : <MoneyText value={c.forward_charge} />) },
    { key: 'status', header: 'Status', cell: c => <Badge tone={STATUS[c.match_status]?.tone ?? 'neutral'}
      label={STATUS[c.match_status]?.label ?? c.match_status} /> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: c => !readOnly && <span className="flex flex-wrap items-center gap-2">
      <span className="w-36"><Input aria-label={`Order reference for ${c.invoice_no} ${c.awb ?? c.order_ref ?? ''}`} placeholder="Order ref"
        value={refs[c.id] ?? ''} onChange={e => setRefs({ ...refs, [c.id]: e.target.value })} /></span>
      <Button variant="secondary" disabled={busy || !refs[c.id]}
        onClick={() => patch(c, { action: 'match', order_ref: refs[c.id] })}>Match</Button>
      <Button variant="secondary" disabled={busy} onClick={() => patch(c, { action: 'ignore' })}>
        Ignore<span className="sr-only"> {c.invoice_no}</span></Button></span> },
  ];
  const unbalanced = result?.invoices.filter(i => i.footing_status === 'unbalanced') ?? [];

  return <div className="flex flex-col gap-4">
    {(error || queue.error) && <ErrorState message={error || queue.error!} retry={queue.error ? queue.retry : undefined} />}
    {!readOnly && <form onSubmit={submit} aria-label="Import courier invoice">
      <Panel title="Import courier invoice" footer="Columns: awb or order_ref, invoice_no, invoice_date (YYYY-MM-DD),
        forward_charge, return_charge, cod_charge, rto_charge, other_charge, gst_on_charges, currency, shipment_status,
        invoice_total. Other columns (names, addresses, phones) are dropped and never stored.">
        <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Store">{p => <Select {...p} value={storeId || stores[0]?.id || ''}
            onChange={e => setStoreId(e.target.value)}>{stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
          <Field label="Provider code">{p => <Input {...p} required pattern="^[a-z][a-z0-9_]{1,29}$" placeholder="courier_b"
            value={provider} onChange={e => setProvider(e.target.value.trim().toLowerCase())} />}</Field>
          <Field label="CSV file">{p => <Input {...p} type="file" required accept=".csv,text/csv"
            onChange={e => setFile(e.target.files?.[0] ?? null)} />}</Field>
          <div><Button type="submit" loading={busy} icon={<Upload size={16} aria-hidden="true" />}>Import</Button></div>
        </div>
      </Panel>
    </form>}
    {result && <Panel title="Import result" footer={result.dropped_columns.length > 0
      ? `Dropped columns: ${result.dropped_columns.join(', ')}` : undefined}>
      <div className="flex flex-col gap-2">
        <Notice tone="success">
          <p className="m-0">Imported {result.rows} line{result.rows === 1 ? '' : 's'}</p>
          <p className="m-0">{Object.entries(result.by_status).map(([k, n]) => `${n} ${STATUS[k]?.label.toLowerCase() ?? k}`).join(' · ')}
            {result.duplicates > 0 && ` · ${result.duplicates} already imported`}</p>
        </Notice>
        {unbalanced.map(i => <Notice key={i.invoice_no} tone="warning">
          Invoice {i.invoice_no} does not add up (difference <MoneyText value={i.variance === null ? null
            : { amount: i.variance, currency: i.currency }} />); its lines are held</Notice>)}
      </div>
    </Panel>}
    {!!queue.data?.held_invoices.length && <Panel title="Held invoices">
      <ul className="m-0 flex flex-col gap-1 pl-5">{queue.data.held_invoices.map(h => <li key={h.invoice_no}>
        {h.provider_code} {h.invoice_no} ({h.invoice_date}): lines differ from the invoice total by <MoneyText value={h.variance} />
      </li>)}</ul></Panel>}
    <Panel title="Unmatched courier charges" flush>
      <DataTable caption="Unmatched courier charges" columns={columns} rows={queue.data?.items ?? []} rowKey={c => c.id}
        loading={queue.loading && !queue.data}
        empty={{ title: 'Nothing to match', detail: 'Every imported courier charge is matched to an order.' }} />
    </Panel>
  </div>;
}
