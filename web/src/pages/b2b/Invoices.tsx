import { useState } from 'react';
import { EmptyState, ErrorState, StatusBadge } from '../../components/ui';
import { send } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { MoneyText } from '../../components/atoms/Money';
import { percent } from '../../utils/format';
import { useRunner } from '../../hooks/useRunner';
import { Preview, ReadOnlyNote, RecordOnly, inr, useLookups, type B2BProps } from './B2B';

/* Invoices & credit notes (SCR-124; REQ-107, REQ-108, REQ-180, REQ-182). Maker != checker: the
   person who drafted a document never approves or posts it (the API enforces this too). */
interface Row {
  id: string; doc_no: string | null; doc_date: string; status: string; supply_type: string; place_of_supply: string | null;
  taxable_total: string; cgst_total: string; sgst_total: string; igst_total: string; grand_total: string;
  dedup_status: string; external_ref: string | null; revision: number; source: string; customer: string;
  customer_code: string; maker: string | null; checker: string | null; maker_id: string | null; entity: string;
}
interface Note {
  id: string; doc_no: string | null; doc_date: string; status: string; reason: string; grand_total: string; taxable_total: string;
  revision: number; maker_id: string; linked_invoice_id: string; invoice_no: string | null; customer: string; gst_deadline: string | null;
}
interface Detail extends Row {
  legal_entity_id: string; fy: string; irn: string | null; ewb_no: string | null; rate_missing: boolean; freight_taxable: string;
  lines: { id: string; line_no: number; sku: string; hsn: string; qty: string; list_price: string; disc_pct: string;
    taxable: string; gst_rate: string; cgst: string; sgst: string; igst: string; warehouse: string; foc: boolean;
    credited_qty: string; credited_taxable: string }[];
  credit_notes: Note[];
  dedup_checks: { candidate_source: string; rule: string; outcome: string }[];
}
const TONE: Record<string, 'neutral' | 'info' | 'success' | 'danger'> = { draft: 'neutral', approved: 'info', posted: 'success', cancelled: 'danger' };
const LABEL: Record<string, string> = { draft: 'Draft', approved: 'Approved', posted: 'Posted', cancelled: 'Cancelled' };
const SUPPLY: Record<string, string> = { intra_state: 'Intra-state', inter_state: 'Inter-state', sez_lut: 'SEZ (LUT)', sez_igst: 'SEZ (IGST)' };
const DEDUP: Record<string, string> = { warning: 'Possible duplicate', blocked: 'Duplicate of channel order', overridden: 'Duplicate overridden', acknowledged: 'Checked as different' };

export function Invoices(p: B2BProps & { focus?: string }) {
  const [status, setStatus] = useState('');
  const list = useApiGet<{ items: Row[]; credit_notes: Note[]; user_id: string }>(
    p.preview || !p.workspace ? null : `/b2b/invoices?status=${status}`, p.workspace, p.onSessionExpired);
  const [open, setOpen] = useState<string | undefined>(p.focus);
  const [refresh, setRefresh] = useState(0);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); setRefresh(n => n + 1); });
  const lk = useLookups(p);
  if (p.preview) return <Preview />;
  const me = list.data?.user_id;
  const notes = list.data?.credit_notes ?? [];
  const external = (entity: string, docType: string) => lk.data?.series.find(s => (!entity || s.legal_entity_id === entity) && s.doc_type === docType)?.numbering_mode !== 'internal';
  async function post(path: string, revision: number, entity: string, docType: string) {
    let doc_no: string | null = null;
    if (external(entity, docType)) {
      doc_no = window.prompt('Number issued by your accounting system (up to 16 characters)')?.trim() || null;
      if (!doc_no) return;
    }
    await send('POST', path, p.workspace, p.csrf, { revision, ...(doc_no ? { doc_no } : {}) });
  }
  return <>
    <ReadOnlyNote on={!p.canWrite && !p.canApprove} />
    {(error || list.error) && <ErrorState message={error || list.error!} />}
    <section className="panel data-table b2b-table" aria-label="Invoices">
      <div className="table-toolbar"><h2 className="panel-title">Invoices</h2>
        <div className="table-tabs" role="group" aria-label="Status">{['', 'draft', 'approved', 'posted', 'cancelled'].map(s =>
          <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)}>{s ? LABEL[s] : 'All'}</button>)}</div></div>
      <div className="table-scroll"><table><caption className="sr-only">B2B invoices</caption>
        <thead><tr><th scope="col">Document</th><th scope="col">Customer</th><th scope="col">Date</th><th scope="col">Status</th>
          <th scope="col">Supply</th><th scope="col" className="numeric">Taxable</th><th scope="col" className="numeric">CGST</th>
          <th scope="col" className="numeric">SGST</th><th scope="col" className="numeric">IGST</th><th scope="col" className="numeric">Total</th>
          <th scope="col">Maker · checker</th></tr></thead>
        <tbody>{(list.data?.items ?? []).map(r => [
          <tr key={r.id}>
            <th scope="row"><button type="button" className="text-button" aria-expanded={open === r.id}
              onClick={() => setOpen(open === r.id ? undefined : r.id)}>{r.doc_no ?? `Draft · ${r.customer_code}`}</button>
              {r.dedup_status in DEDUP && <span className="tiny block">{DEDUP[r.dedup_status]}</span>}
              {r.source === 'import' && <span className="tiny muted block">Imported</span>}</th>
            <td>{r.customer}</td><td>{r.doc_date}</td>
            <td><StatusBadge tone={TONE[r.status]} label={LABEL[r.status]} /></td>
            <td className="tiny">{SUPPLY[r.supply_type]}{r.place_of_supply ? ` · ${r.place_of_supply}` : ''}</td>
            {(['taxable_total', 'cgst_total', 'sgst_total', 'igst_total', 'grand_total'] as const).map(k =>
              <td key={k} className="numeric"><MoneyText value={inr(r[k])} /></td>)}
            <td className="tiny">{r.maker ?? '—'} · {r.checker ?? '—'}</td></tr>,
          open === r.id && <tr key={`${r.id}-detail`}><td colSpan={11}>
            <InvoiceDetail key={`${r.id}:${r.revision}:${refresh}`} {...p} id={r.id} me={me} busy={busy} run={run} post={post} />
          </td></tr>,
        ])}
          {!list.loading && !list.data?.items.length && <tr><td colSpan={11}><EmptyState title="No invoices" detail="Create a draft under New invoice." /></td></tr>}
        </tbody></table></div>
    </section>
    <section className="panel data-table b2b-table" aria-label="Credit notes">
      <div className="table-toolbar"><h2 className="panel-title">Credit notes</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">B2B credit notes</caption>
        <thead><tr><th scope="col">Credit note</th><th scope="col">Invoice</th><th scope="col">Customer</th><th scope="col">Reason</th>
          <th scope="col">Status</th><th scope="col" className="numeric">Taxable</th><th scope="col" className="numeric">Total</th>
          <th scope="col">GST deadline</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{notes.map(n => <tr key={n.id}>
          <th scope="row">{n.doc_no ?? 'Draft'}</th><td>{n.invoice_no}</td><td>{n.customer}</td><td className="tiny">{n.reason.replace(/_/g, ' ')}</td>
          <td><StatusBadge tone={TONE[n.status]} label={LABEL[n.status]} /></td>
          <td className="numeric"><MoneyText value={inr(n.taxable_total)} /></td><td className="numeric"><MoneyText value={inr(n.grand_total)} /></td>
          <td className="tiny">{n.gst_deadline ?? '—'}</td>
          <td>{p.canApprove && n.maker_id !== me && n.status === 'draft' && <button type="button" className="secondary-button" disabled={busy}
            aria-label={`Approve credit note for ${n.invoice_no}`}
            onClick={() => void run(() => send('POST', `/b2b/credit-notes/${n.id}/approve`, p.workspace, p.csrf, { revision: n.revision }))}>Approve</button>}
            {p.canApprove && n.maker_id !== me && n.status === 'approved' && <button type="button" className="primary-button" disabled={busy}
              aria-label={`Post credit note for ${n.invoice_no}`}
              onClick={() => void run(() => post(`/b2b/credit-notes/${n.id}/post`, n.revision, '', 'credit_note'))}>Post</button>}</td></tr>)}
          {!notes.length && <tr><td colSpan={9}><EmptyState title="No credit notes" detail="Credit notes are raised from a posted invoice." /></td></tr>}
        </tbody></table></div>
    </section>
    <RecordOnly />
  </>;
}

function InvoiceDetail(p: B2BProps & { id: string; me?: string; busy: boolean; run: (a: () => Promise<unknown>) => Promise<boolean>;
  post: (path: string, revision: number, entity: string, docType: string) => Promise<void> }) {
  const d = useApiGet<Detail>(`/b2b/invoices/${p.id}`, p.workspace, p.onSessionExpired);
  const [cn, setCn] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('sales_return');
  const [cnDate, setCnDate] = useState('');
  const [refs, setRefs] = useState({ irn: '', ewb_no: '' });
  if (d.error) return <ErrorState message={d.error} />;
  if (!d.data) return <p className="tiny">Loading…</p>;
  const inv = d.data;
  const mine = inv.maker_id === p.me;
  const act = (path: string, body: object) => () => void p.run(() => send('POST', `/b2b/invoices/${inv.id}/${path}`, p.workspace, p.csrf, body));
  const cancelNote = inv.credit_notes.find(n => n.reason === 'invoice_cancellation' && n.status === 'posted');
  return <div className="b2b-detail" aria-label={`Invoice ${inv.doc_no ?? 'draft'} detail`}>
    <div className="table-scroll"><table><caption className="sr-only">Lines</caption>
      <thead><tr><th scope="col">Line</th><th scope="col">HSN</th><th scope="col" className="numeric">Qty</th><th scope="col" className="numeric">List price</th>
        <th scope="col" className="numeric">Taxable</th><th scope="col" className="numeric">GST rate</th><th scope="col" className="numeric">GST</th>
        <th scope="col">Warehouse</th>{inv.status === 'posted' && <th scope="col">Credit qty / value</th>}</tr></thead>
      <tbody>{inv.lines.map(l => <tr key={l.id}>
        <th scope="row">{l.line_no}. {l.sku}{l.foc && <span className="tiny block">Free of cost</span>}</th><td>{l.hsn}</td>
        <td className="numeric">{l.qty}</td><td className="numeric"><MoneyText value={inr(l.list_price)} /></td>
        <td className="numeric"><MoneyText value={inr(l.taxable)} /></td>
        <td className="numeric">{inv.rate_missing && /^0(\.0+)?$/.test(l.gst_rate) ? 'Missing' : percent(l.gst_rate, 2)}</td>
        <td className="numeric">{/^0(\.0+)?$/.test(l.cgst) ? <MoneyText value={inr(l.igst)} /> : <>CGST <MoneyText value={inr(l.cgst)} /> + SGST <MoneyText value={inr(l.sgst)} /></>}</td><td>{l.warehouse}</td>
        {inv.status === 'posted' && <td><input aria-label={`Credit quantity for line ${l.line_no}`} inputMode="decimal" size={6} placeholder={`≤ ${l.qty}`}
          value={cn[l.id] ?? ''} onChange={e => setCn({ ...cn, [l.id]: e.target.value.trim() })} /></td>}</tr>)}</tbody></table></div>
    {inv.rate_missing && <p className="tiny" role="status">A line has no approved GST rate for its HSN on this date; add it in Tax masters before approval.</p>}
    {inv.dedup_checks.length > 0 && <p className="tiny" role="status">Duplicate check: {inv.dedup_checks.map(c => `${c.outcome} (${c.candidate_source.replace(/_/g, ' ')}, ${c.rule.replace(/_/g, ' ')})`).join('; ')}</p>}
    <div className="inline-actions">
      {inv.status === 'draft' && p.canWrite && inv.dedup_status !== 'acknowledged' &&
        <button type="button" className="secondary-button" disabled={p.busy} onClick={act('acknowledge', { revision: inv.revision })}>Check for duplicates</button>}
      {inv.status === 'draft' && p.canApprove && (mine
        ? <span className="tiny muted">You made this draft, so someone else approves it.</span>
        : <button type="button" className="primary-button" disabled={p.busy} onClick={act('approve', { revision: inv.revision })}>Approve</button>)}
      {inv.status === 'draft' && p.canApprove && !mine && <button type="button" className="secondary-button" disabled={p.busy}
        onClick={() => { const r = window.prompt('Reason the B2B invoice is the source of truth'); if (r) act('dedup-override', { revision: inv.revision, reason: r })(); }}>Override duplicate block</button>}
      {inv.status === 'draft' && p.canWrite && <button type="button" className="secondary-button" disabled={p.busy}
        onClick={() => void p.run(() => send('DELETE', `/b2b/invoices/${inv.id}?revision=${inv.revision}`, p.workspace, p.csrf))}>Delete draft</button>}
      {inv.status === 'approved' && p.canApprove && !mine && <button type="button" className="primary-button" disabled={p.busy}
        onClick={() => void p.run(() => p.post(`/b2b/invoices/${inv.id}/post`, inv.revision, inv.legal_entity_id, 'invoice'))}>Post invoice</button>}
      {inv.status === 'approved' && (p.canWrite || p.canApprove) && <button type="button" className="secondary-button" disabled={p.busy} onClick={act('reopen', { revision: inv.revision })}>Reopen</button>}
      {inv.status === 'posted' && p.canWrite && <>
        <label className="topbar-field"><span>Credit note date</span><input type="date" value={cnDate} min={inv.doc_date}
          onChange={e => setCnDate(e.target.value)} /></label>
        <label className="topbar-field"><span>Reason</span><select value={reason} onChange={e => setReason(e.target.value)}>
          <option value="sales_return">Sales return</option><option value="price_adjustment">Price adjustment</option>
          <option value="scheme_rebate">Scheme / rebate</option><option value="deficiency">Deficiency</option><option value="other">Other</option></select></label>
        <button type="button" className="secondary-button" disabled={p.busy || !cnDate || !Object.values(cn).some(Boolean)} onClick={() => void p.run(() =>
          send('POST', '/b2b/credit-notes', p.workspace, p.csrf, { invoice_id: inv.id, doc_date: cnDate, reason,
            lines: Object.entries(cn).filter(([, q]) => q).map(([id, qty]) => ({ invoice_line_id: id, qty })) }))}>Draft credit note</button>
        <button type="button" className="secondary-button" disabled={p.busy || !cnDate} onClick={() => void p.run(() =>
          send('POST', '/b2b/credit-notes', p.workspace, p.csrf, { invoice_id: inv.id, doc_date: cnDate, reason: 'invoice_cancellation' }))}>Draft cancellation note</button></>}
      {inv.status === 'posted' && p.canApprove && cancelNote && <button type="button" className="secondary-button" disabled={p.busy}
        onClick={() => { const r = window.prompt('Cancellation reason'); if (r) act('cancel', { revision: inv.revision, reason: r, credit_note_id: cancelNote.id })(); }}>Cancel invoice</button>}
    </div>
    {inv.status === 'posted' && p.canApprove && (!inv.irn || !inv.ewb_no) && <form className="batch-form" aria-label="Record compliance references"
      onSubmit={e => { e.preventDefault(); act('compliance-refs', { revision: inv.revision, irn: refs.irn || null, ewb_no: refs.ewb_no || null })(); }}>
      {!inv.irn && <label className="topbar-field wide-field"><span>IRN (obtained from the IRP)</span><input pattern="^[0-9a-fA-F]{64}$" value={refs.irn} onChange={e => setRefs({ ...refs, irn: e.target.value.trim() })} /></label>}
      {!inv.ewb_no && <label className="topbar-field"><span>E-way bill no.</span><input pattern="^\d{12}$" value={refs.ewb_no} onChange={e => setRefs({ ...refs, ewb_no: e.target.value.trim() })} /></label>}
      <button type="submit" className="secondary-button" disabled={p.busy || (!refs.irn && !refs.ewb_no)}>Record references</button>
      <p className="tiny muted">References are recorded once after you obtain them elsewhere; the app does not generate or verify them.</p>
    </form>}
    {inv.status === 'approved' && <p className="tiny muted">Posting gives the invoice its number. Posted invoices can only be corrected by a credit note.</p>}
    <p className="tiny muted">Freight charged <MoneyText value={inr(inv.freight_taxable)} /> is taxed at the main line's rate. Amounts are in whole paise from approval.</p>
  </div>;
}
