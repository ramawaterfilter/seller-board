import { useState, type FormEvent } from 'react';
import { Upload } from 'lucide-react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState } from '../../components/ui';
import { send } from '../../costsApi';
import { useApiGet, type MoneyValue } from '../../profitApi';
import { MoneyText } from '../profit/format';

/* CON-32 courier / 3PL actual charges on SCR-033 (F-D16 CONDITIONAL, CALC-105). The canonical
   CSV is read in the browser and sent as text; consignee columns are dropped by the server
   before anything is stored. Matched charges replace the profile estimate of their order;
   unmatched ones stay in totals on the upload store until matched by hand. */
interface Charge {
  id: string; invoice_no: string; invoice_date: string; awb: string | null; order_ref: string | null;
  forward_charge: MoneyValue; return_charge: MoneyValue; cod_charge: MoneyValue; rto_charge: MoneyValue;
  other_charge: MoneyValue; shipment_status: string; match_status: string; matched_order: string | null;
  revision: number;
}
interface ImportResult {
  rows: number; duplicates: number; by_status: Record<string, number>; dropped_columns: string[];
  invoices: { invoice_no: string; footing_status: string; variance: string | null; currency: string }[];
}
interface Props {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
  stores: { id: string; name: string }[];
}
const MAX_BYTES = 10 * 1024 * 1024;
const STATUS_LABELS: Record<string, string> = { matched: 'Matched', manual: 'Matched by hand', unmatched: 'Unmatched',
  ambiguous: 'Ambiguous', disputed: 'Disputed', ignored: 'Ignored' };

export function CourierActuals({ workspace, csrf, preview, readOnly, onSessionExpired, stores }: Props) {
  const status = useApiGet<{ enabled: boolean }>(preview || !workspace ? null : '/courier/status', workspace, onSessionExpired);
  const enabled = !!status.data?.enabled;
  const queue = useApiGet<{ items: Charge[]; summary: Record<string, number>;
    held_invoices: { invoice_no: string; provider_code: string; invoice_date: string; variance: MoneyValue }[] }>(
    enabled ? '/courier/charges?match_status=open' : null, workspace, onSessionExpired);
  const [storeId, setStoreId] = useState('');
  const [provider, setProvider] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [refs, setRefs] = useState<Record<string, string>>({});
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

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
    });
  }
  const patch = (c: Charge, body: Record<string, string>) =>
    void run(() => send('PATCH', `/courier/charges/${c.id}`, workspace, csrf, { revision: c.revision, ...body }));

  if (preview || !status.data) return null;
  if (!enabled) return <section className="panel" aria-label="Courier invoices">
    <h2 className="panel-title">Courier invoices</h2>
    <p className="tiny muted">Importing actual courier and 3PL charges is switched off until the provider file layouts are
      confirmed. Shipping and return costs use the profiles above, labelled as estimates.</p></section>;
  const items = queue.data?.items ?? [];
  const total = (c: Charge) => ['forward_charge', 'return_charge', 'cod_charge', 'rto_charge', 'other_charge']
    .map(k => c[k as keyof Charge] as MoneyValue).filter(m => m.amount !== '0.0000');
  return <>
    {(error || queue.error) && <ErrorState message={error || queue.error!} retry={queue.error ? queue.retry : undefined} />}
    {!readOnly && <form className="panel batch-form" onSubmit={submit} aria-label="Import courier invoice">
      <h2 className="panel-title">Import courier invoice</h2>
      <label className="topbar-field"><span>Store</span><select value={storeId || stores[0]?.id || ''}
        onChange={e => setStoreId(e.target.value)}>{stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <label className="topbar-field"><span>Provider code</span><input required pattern="^[a-z][a-z0-9_]{1,29}$" placeholder="courier_b"
        value={provider} onChange={e => setProvider(e.target.value.trim().toLowerCase())} /></label>
      <label className="topbar-field wide-field"><span>CSV file</span><input type="file" required accept=".csv,text/csv"
        onChange={e => setFile(e.target.files?.[0] ?? null)} /></label>
      <button type="submit" className="primary-button" disabled={busy}><Upload size={16} aria-hidden="true" />Import</button>
      <p className="tiny muted">Columns: awb or order_ref, invoice_no, invoice_date (YYYY-MM-DD), forward_charge, return_charge,
        cod_charge, rto_charge, other_charge, gst_on_charges, currency, shipment_status, invoice_total. Other columns
        (names, addresses, phones) are dropped and never stored.</p>
    </form>}
    {result && <section className="panel" role="status" aria-label="Import result">
      <h2 className="panel-title">Imported {result.rows} line{result.rows === 1 ? '' : 's'}</h2>
      <p className="tiny">{Object.entries(result.by_status).map(([k, n]) => `${n} ${STATUS_LABELS[k]?.toLowerCase() ?? k}`).join(' · ')}
        {result.duplicates > 0 && ` · ${result.duplicates} already imported`}</p>
      {result.invoices.filter(i => i.footing_status === 'unbalanced').map(i => <p key={i.invoice_no} className="tiny">
        Invoice {i.invoice_no} does not add up (difference {i.variance} {i.currency}); its lines are held.</p>)}
      {result.dropped_columns.length > 0 && <p className="tiny muted">Dropped columns: {result.dropped_columns.join(', ')}</p>}
    </section>}
    {!!queue.data?.held_invoices.length && <section className="panel" aria-label="Held courier invoices">
      <h2 className="panel-title">Held invoices</h2>
      <ul className="tiny">{queue.data.held_invoices.map(h => <li key={h.invoice_no}>{h.provider_code} {h.invoice_no} ({h.invoice_date}):
        lines differ from the invoice total by <MoneyText value={h.variance} /></li>)}</ul></section>}
    <section className="panel data-table" aria-label="Unmatched courier charges">
      <h2 className="panel-title">Unmatched courier charges</h2>
      <div className="table-scroll"><table><caption className="sr-only">Unmatched courier charges</caption>
        <thead><tr><th scope="col">Invoice</th><th scope="col">AWB / reference</th><th scope="col" className="numeric">Charges</th>
          <th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{items.map(c => <tr key={c.id}>
          <th scope="row">{c.invoice_no}<span className="tiny muted block">{c.invoice_date}</span></th>
          <td className="tiny">{c.awb ?? '—'}<span className="block">{c.order_ref ?? '—'}</span></td>
          <td className="numeric">{total(c).map((m, i) => <span key={i} className="block"><MoneyText value={m} /></span>)}</td>
          <td>{STATUS_LABELS[c.match_status] ?? c.match_status}</td>
          <td>{!readOnly && <span className="inline-actions">
            <input aria-label={`Order reference for ${c.invoice_no} ${c.awb ?? c.order_ref ?? ''}`} placeholder="Order ref"
              value={refs[c.id] ?? ''} onChange={e => setRefs({ ...refs, [c.id]: e.target.value })} />
            <button type="button" className="secondary-button" disabled={busy || !refs[c.id]}
              onClick={() => patch(c, { action: 'match', order_ref: refs[c.id] })}>Match</button>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => patch(c, { action: 'ignore' })}>
              Ignore<span className="sr-only"> {c.invoice_no}</span></button></span>}</td>
        </tr>)}
          {!queue.loading && !items.length && <tr><td colSpan={5}><EmptyState title="Nothing to match"
            detail="Every imported courier charge is matched to an order." /></td></tr>}
        </tbody></table></div></section>
  </>;
}
