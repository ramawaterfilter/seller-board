import { useState } from 'react';
import { Badge, Button, Input, MoneyText, Select, Text, type BadgeTone } from '../../../components/atoms';
import { ConfirmDelete, Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { percent } from '../../../utils/format';
import { useRunner } from '../../../hooks/useRunner';
import type { Detail, InvoicesProps, Line, Note, Post, Row, Run, Series } from './Invoices.Types';

/* Invoices & credit notes (SCR-124; REQ-107, REQ-108, REQ-180, REQ-182). Maker != checker: the
   person who drafted a document never approves it (the API enforces this too); once someone else
   approved it, the maker or the checker may post it (spec §7.4). Posted
   documents are read-only and corrected only by a credit note. No IRN or e-way bill is generated. */
const TONE: Record<string, BadgeTone> = { draft: 'neutral', approved: 'info', posted: 'success', cancelled: 'danger' };
const LABEL: Record<string, string> = { draft: 'Draft', approved: 'Approved', posted: 'Posted', cancelled: 'Cancelled' };
const SUPPLY: Record<string, string> = { intra_state: 'Intra-state', inter_state: 'Inter-state', sez_lut: 'SEZ (LUT)', sez_igst: 'SEZ (IGST)',
  export_lut: 'Export (LUT)', export_igst: 'Export (IGST)', vat: 'VAT' };
const DEDUP: Record<string, string> = { warning: 'Possible duplicate', blocked: 'Duplicate of channel order', overridden: 'Duplicate overridden', acknowledged: 'Checked as different' };
const REASON: Record<string, string> = { sales_return: 'Sales return', price_adjustment: 'Price adjustment', scheme_rebate: 'Scheme / rebate',
  deficiency: 'Deficiency', other: 'Other', invoice_cancellation: 'Invoice cancellation' };
const money = (amount: string | null, currency: string) => (amount == null ? null : { amount, currency });
const zero = (v: string) => /^0(\.0+)?$/.test(v);
const status = (s: string) => <Badge tone={TONE[s] ?? 'neutral'} label={LABEL[s] ?? s} />;
/** Money columns in the document's own currency (INR, an export currency or a VAT entity's store currency). */
const amounts = <T extends { currency: string },>(cols: [keyof T & string, string][]): DataColumn<T>[] =>
  cols.map(([k, header]) => ({ key: k, header, align: 'right', cell: r => <MoneyText value={money(r[k] as string, r.currency)} /> }));

function RecordOnly() {
  return <Text as="p" size="xs" tone="muted">Records only: the app never generates an e-invoice (IRN) or e-way bill and never files GST returns.
    GST and VAT rates come from the approved rate masters (Tax masters) and are not CA-confirmed.</Text>;
}

export function Invoices(p: InvoicesProps) {
  const [filter, setFilter] = useState('');
  const off = p.preview || !p.workspace;
  const list = useApiGet<{ items: Row[]; credit_notes: Note[]; user_id: string }>(
    off ? null : `/b2b/invoices?status=${filter}`, p.workspace, p.onSessionExpired);
  const [open, setOpen] = useState<string | undefined>(p.focus);
  const [refresh, setRefresh] = useState(0);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { list.retry(); setRefresh(n => n + 1); });
  const lk = useApiGet<{ series: Series[] }>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const me = list.data?.user_id;
  const items = list.data?.items ?? [];
  const notes = list.data?.credit_notes ?? [];
  const openRow = items.find(r => r.id === open);
  const external = (entity: string, docType: string) =>
    lk.data?.series.find(s => (!entity || s.legal_entity_id === entity) && s.doc_type === docType)?.numbering_mode !== 'internal';
  async function post(path: string, revision: number, entity: string, docType: string) {
    let doc_no: string | null = null;
    if (external(entity, docType)) {
      doc_no = window.prompt('Number issued by your accounting system (up to 16 characters)')?.trim() || null;
      if (!doc_no) return;
    }
    await send('POST', path, p.workspace, p.csrf, { revision, ...(doc_no ? { doc_no } : {}) });
  }

  const invoiceColumns: DataColumn<Row>[] = [
    { key: 'doc', header: 'Document', rowHeader: true, cell: r => <>
      <Button variant="ghost" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? undefined : r.id)}>
        {r.doc_no ?? `Draft · ${r.customer_code}`}</Button>
      {r.dedup_status in DEDUP && <Text block size="xs">{DEDUP[r.dedup_status]}</Text>}
      {r.source === 'import' && <Text block size="xs" tone="muted">Imported</Text>}
      {r.discount_reason && <Text block size="xs">Discount above list maximum</Text>}</> },
    { key: 'customer', header: 'Customer', cell: r => r.customer },
    { key: 'date', header: 'Date', cell: r => r.doc_date, className: 'whitespace-nowrap' },
    { key: 'status', header: 'Status', cell: r => status(r.status) },
    { key: 'supply', header: 'Supply', cell: r => <Text size="xs">{SUPPLY[r.supply_type]}{r.place_of_supply ? ` · ${r.place_of_supply}` : ''}</Text> },
    ...amounts<Row>([['taxable_total', 'Taxable']]),
    { key: 'tax', header: 'Tax', align: 'right', cell: r => (r.supply_type === 'vat' ? <>VAT <MoneyText value={money(r.vat_total, r.currency)} /></>
      : zero(r.cgst_total) ? <>IGST <MoneyText value={money(r.igst_total, r.currency)} /></>
      : <>CGST <MoneyText value={money(r.cgst_total, r.currency)} /> + SGST <MoneyText value={money(r.sgst_total, r.currency)} /></>) },
    ...amounts<Row>([['grand_total', 'Total']]),
    { key: 'people', header: 'Maker · checker', cell: r => <Text size="xs">{r.maker ?? '—'} · {r.checker ?? '—'}</Text> },
  ];
  const noteColumns: DataColumn<Note>[] = [
    { key: 'note', header: 'Credit note', rowHeader: true, cell: n => n.doc_no ?? 'Draft' },
    { key: 'invoice', header: 'Invoice', cell: n => n.invoice_no },
    { key: 'customer', header: 'Customer', cell: n => n.customer },
    { key: 'reason', header: 'Reason', cell: n => <Text size="xs">{REASON[n.reason] ?? n.reason.replace(/_/g, ' ')}</Text> },
    { key: 'status', header: 'Status', cell: n => status(n.status) },
    ...amounts<Note>([['taxable_total', 'Taxable'], ['grand_total', 'Total']]),
    { key: 'deadline', header: 'GST deadline', cell: n => <Text size="xs">{zero(n.vat_total) ? n.gst_deadline ?? '—' : '—'}</Text> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: n => p.canApprove && <>
      {n.status === 'draft' && n.maker_id !== me && <Button variant="secondary" disabled={busy} aria-label={`Approve credit note for ${n.invoice_no}`}
        onClick={() => void run(() => send('POST', `/b2b/credit-notes/${n.id}/approve`, p.workspace, p.csrf, { revision: n.revision }))}>Approve</Button>}
      {n.status === 'approved' && <Button disabled={busy} aria-label={`Post credit note for ${n.invoice_no}`}
        onClick={() => void run(() => post(`/b2b/credit-notes/${n.id}/post`, n.revision, n.legal_entity_id, 'credit_note'))}>Post</Button>}</> },
  ];

  return <div className="flex flex-col gap-4">
    {!p.canWrite && !p.canApprove && <Notice tone="warning">Read only: changes on this screen need the B2B maker role and are not available in demo workspaces</Notice>}
    {(error || list.error) && <ErrorState message={error || list.error!} retry={error ? undefined : list.retry} />}
    <Panel title="Invoices" flush actions={<div role="group" aria-label="Status" className="flex flex-wrap gap-1">
      {['', 'draft', 'approved', 'posted', 'cancelled'].map(s => <Button key={s} variant={filter === s ? 'secondary' : 'ghost'}
        aria-pressed={filter === s} onClick={() => setFilter(s)}>{s ? LABEL[s] : 'All'}</Button>)}</div>}>
      <DataTable caption="B2B invoices" columns={invoiceColumns} rows={items} rowKey={r => r.id}
        loading={list.loading && !list.data} empty={{ title: 'No invoices', detail: 'Create a draft under New invoice.' }} />
    </Panel>
    {openRow && <InvoiceDetail key={`${openRow.id}:${openRow.revision}:${refresh}`} {...p} id={openRow.id} me={me} busy={busy} run={run} post={post} />}
    <Panel title="Credit notes" flush>
      <DataTable caption="B2B credit notes" columns={noteColumns} rows={notes} rowKey={n => n.id} loading={list.loading && !list.data}
        empty={{ title: 'No credit notes', detail: 'Credit notes are raised from a posted invoice.' }} />
    </Panel>
    <RecordOnly />
  </div>;
}

function InvoiceDetail(p: InvoicesProps & { id: string; me?: string; busy: boolean; run: Run; post: Post }) {
  const d = useApiGet<Detail>(`/b2b/invoices/${p.id}`, p.workspace, p.onSessionExpired);
  const [cn, setCn] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('sales_return');
  const [cnDate, setCnDate] = useState('');
  const [refs, setRefs] = useState({ irn: '', ewb_no: '' });
  if (d.error) return <ErrorState message={d.error} retry={d.retry} />;
  if (!d.data) return <Panel title="Invoice detail"><Text as="p" size="sm" tone="muted">Loading…</Text></Panel>;
  const inv = d.data;
  const mine = inv.maker_id === p.me;
  const posted = inv.status === 'posted';
  const act = (path: string, body: object) => () => void p.run(() => send('POST', `/b2b/invoices/${inv.id}/${path}`, p.workspace, p.csrf, body));
  const cancelNote = inv.credit_notes.find(n => n.reason === 'invoice_cancellation' && n.status === 'posted');
  const columns: DataColumn<Line>[] = [
    { key: 'line', header: 'Line', rowHeader: true, cell: l => <>{l.line_no}. {l.sku}{l.foc && <Text block size="xs">Free of cost</Text>}</> },
    { key: 'hsn', header: 'HSN / tax code', cell: l => l.hsn ?? l.tax_code ?? '—' },
    { key: 'qty', header: 'Qty', align: 'right', cell: l => l.qty },
    ...amounts<Line>([['list_price', 'List price'], ['taxable', 'Taxable']]),
    { key: 'rate', header: 'Tax rate', align: 'right', cell: l => (inv.rate_missing && zero(l.gst_rate) ? 'Missing' : percent(l.gst_rate, 2)) },
    { key: 'gst', header: 'Tax', align: 'right', cell: l => (inv.supply_type === 'vat' ? <>VAT <MoneyText value={money(l.vat, l.currency)} /></>
      : zero(l.cgst) ? <MoneyText value={money(l.igst, l.currency)} />
      : <>CGST <MoneyText value={money(l.cgst, l.currency)} /> + SGST <MoneyText value={money(l.sgst, l.currency)} /></>) },
    { key: 'warehouse', header: 'Warehouse', cell: l => l.warehouse },
    ...(posted ? [{ key: 'credit', header: 'Credit qty / value', cell: (l: Line) => <Input aria-label={`Credit quantity for line ${l.line_no}`}
      inputMode="decimal" size={6} placeholder={`≤ ${l.qty}`} value={cn[l.id] ?? ''}
      onChange={e => setCn({ ...cn, [l.id]: e.target.value.trim() })} /> }] : []),
  ];

  return <Panel title={`Invoice ${inv.doc_no ?? 'draft'} detail`} flush
    footer={<>{inv.status === 'approved' && 'Posting gives the invoice its number. Posted invoices can only be corrected by a credit note. '}
      Freight charged <MoneyText value={money(inv.freight_taxable, inv.currency)} /> is taxed at the main line's rate. Amounts are in whole minor units from approval.</>}>
    <DataTable caption="Lines" columns={columns} rows={inv.lines} rowKey={l => l.id} />
    <div className="flex flex-col gap-4 p-4 sm:p-5">
      {inv.discount_reason && <Notice tone="warning">Discount above the price list's maximum. Maker's reason: {inv.discount_reason}</Notice>}
      {inv.rate_missing && <Notice tone="warning">{inv.supply_type === 'vat' ? 'A line has no approved VAT rate for its tax code on this date'
        : 'A line has no approved GST rate for its HSN on this date'}; add it in Tax masters before approval.</Notice>}
      {inv.dedup_checks.length > 0 && <Notice>Duplicate check: {inv.dedup_checks.map(c =>
        `${DEDUP[c.outcome] ?? c.outcome} (${c.candidate_source.replace(/_/g, ' ')}, ${c.rule.replace(/_/g, ' ')})`).join('; ')}</Notice>}
      <div className="flex flex-wrap items-end gap-2">
        {inv.status === 'draft' && p.canWrite && inv.dedup_status !== 'acknowledged' &&
          <Button variant="secondary" disabled={p.busy} onClick={act('acknowledge', { revision: inv.revision })}>Check for duplicates</Button>}
        {inv.status === 'draft' && p.canApprove && (mine
          ? <Text tone="muted" size="xs">You made this draft, so someone else approves it.</Text>
          : <Button disabled={p.busy} onClick={act('approve', { revision: inv.revision })}>Approve</Button>)}
        {inv.status === 'draft' && p.canApprove && !mine && <Button variant="secondary" disabled={p.busy}
          onClick={() => { const r = window.prompt('Reason the B2B invoice is the source of truth'); if (r) act('dedup-override', { revision: inv.revision, reason: r })(); }}>
          Override duplicate block</Button>}
        {inv.status === 'draft' && p.canWrite && <ConfirmDelete name="draft" label="Delete draft" busy={p.busy}
          onConfirm={() => void p.run(() => send('DELETE', `/b2b/invoices/${inv.id}?revision=${inv.revision}`, p.workspace, p.csrf))} />}
        {inv.status === 'approved' && p.canApprove && <Button disabled={p.busy}
          onClick={() => void p.run(() => p.post(`/b2b/invoices/${inv.id}/post`, inv.revision, inv.legal_entity_id, 'invoice'))}>Post invoice</Button>}
        {inv.status === 'approved' && (p.canWrite || p.canApprove) &&
          <Button variant="secondary" disabled={p.busy} onClick={act('reopen', { revision: inv.revision })}>Reopen</Button>}
        {posted && p.canApprove && cancelNote && <Button variant="secondary" disabled={p.busy}
          onClick={() => { const r = window.prompt('Cancellation reason'); if (r) act('cancel', { revision: inv.revision, reason: r, credit_note_id: cancelNote.id })(); }}>
          Cancel invoice</Button>}
      </div>
      {posted && p.canWrite && <div role="group" aria-label="Draft a credit note" className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Credit note date">{c => <Input {...c} type="date" value={cnDate} min={inv.doc_date} onChange={e => setCnDate(e.target.value)} />}</Field>
          <Field label="Reason">{c => <Select {...c} value={reason} onChange={e => setReason(e.target.value)}>
            <option value="sales_return">Sales return</option><option value="price_adjustment">Price adjustment</option>
            <option value="scheme_rebate">Scheme / rebate</option><option value="deficiency">Deficiency</option><option value="other">Other</option></Select>}</Field>
          <div className="flex flex-wrap gap-2 sm:col-span-2">
          <Button variant="secondary" disabled={p.busy || !cnDate || !Object.values(cn).some(Boolean)} onClick={() => void p.run(() =>
            send('POST', '/b2b/credit-notes', p.workspace, p.csrf, { invoice_id: inv.id, doc_date: cnDate, reason,
              lines: Object.entries(cn).filter(([, q]) => q).map(([id, qty]) => ({ invoice_line_id: id, qty })) }))}>Draft credit note</Button>
          <Button variant="secondary" disabled={p.busy || !cnDate} onClick={() => void p.run(() =>
            send('POST', '/b2b/credit-notes', p.workspace, p.csrf, { invoice_id: inv.id, doc_date: cnDate, reason: 'invoice_cancellation' }))}>
            Draft cancellation note</Button></div></div>}
      {posted && p.canApprove && inv.supply_type !== 'vat' && (!inv.irn || !inv.ewb_no) && <form aria-label="Record compliance references" className="flex flex-col gap-2"
        onSubmit={e => { e.preventDefault(); act('compliance-refs', { revision: inv.revision, irn: refs.irn || null, ewb_no: refs.ewb_no || null })(); }}>
        <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {!inv.irn && <Field label="IRN (obtained from the IRP)" className="sm:col-span-2">{c => <Input {...c} pattern="^[0-9a-fA-F]{64}$"
            value={refs.irn} onChange={e => setRefs({ ...refs, irn: e.target.value.trim() })} />}</Field>}
          {!inv.ewb_no && <Field label="E-way bill no.">{c => <Input {...c} pattern="^\d{12}$"
            value={refs.ewb_no} onChange={e => setRefs({ ...refs, ewb_no: e.target.value.trim() })} />}</Field>}
          <div><Button type="submit" variant="secondary" disabled={p.busy || (!refs.irn && !refs.ewb_no)}>Record references</Button></div>
        </div>
        <Text as="p" size="xs" tone="muted">References are recorded once after you obtain them elsewhere; the app does not generate or verify them.</Text>
      </form>}
    </div>
  </Panel>;
}
