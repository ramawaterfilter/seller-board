import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { Badge, Button, Input, Select, Text } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { percent } from '../../../utils/format';
import { useRunner } from '../../../hooks/useRunner';
import type { EntitySettings, Flag, Lut, Masters, Rate, Run, Series, TaxMastersProps, VatRate } from './TaxMasters.Types';

/* Tax masters (SCR-128; REQ-113). Rates, thresholds and settings are configurable data labelled
   UNVERIFIED until the CA confirms them. A rate is usable only after a checker other than its maker
   approves it. Compliance reminders are read-only: the app never generates an IRN or e-way bill.
   CC-002: each entity has a tax regime; GST fields and HSN rates apply to GST_SELLER entities, the
   VAT number and the VAT rate master (tax code x rate) to VAT_SELLER entities. */
const AMOUNT = '^\\d{1,14}(\\.\\d{1,4})?$';
const RATIO = '^(0(\\.\\d{1,6})?|1(\\.0{1,6})?)$';
const REGIMES: [EntitySettings['tax_regime'], string][] = [['GST_SELLER', 'GST (India)'], ['VAT_SELLER', 'VAT (seller registered)']];
const GST = (s: EntitySettings) => s.tax_regime === 'GST_SELLER';
const VAT = (s: EntitySettings) => s.tax_regime === 'VAT_SELLER';
const FORM = 'grid items-end gap-4 p-4 sm:grid-cols-2 sm:p-5 lg:grid-cols-4';
const FLAG: Record<string, string> = { irn_missing: 'IRN not recorded', irn_late: 'IRN past 30 days', ewb_missing: 'E-way bill not recorded', hsn_digits_short: 'HSN digits short' };
const SERIES: DataColumn<Series>[] = [
  { key: 'entity', header: 'Entity · FY', rowHeader: true, cell: s => `${s.entity} · ${s.fy}` },
  { key: 'doc', header: 'Document', cell: s => (s.doc_type === 'credit_note' ? 'Credit note' : 'Invoice') },
  { key: 'mode', header: 'Numbering', cell: s => (s.numbering_mode === 'internal' ? `Automatic, gap-free (${s.prefix}…)` : 'Number from your accounting system') },
  { key: 'next', header: 'Next', cell: s => <Text size="xs">{s.numbering_mode === 'internal'
    ? `${s.prefix}${String(s.next_no).padStart(s.pad_width, '0')}` : 'Entered at posting'}</Text> },
];
const LUTS: DataColumn<Lut>[] = [
  { key: 'ref', header: 'Reference', rowHeader: true, cell: l => l.lut_ref },
  { key: 'entity', header: 'Entity', cell: l => l.entity },
  { key: 'fy', header: 'FY', cell: l => l.fy },
  { key: 'valid', header: 'Valid', cell: l => <Text size="xs">{l.valid_from} → {l.valid_to}</Text> },
];
const FLAGS: DataColumn<Flag>[] = [
  { key: 'invoice', header: 'Invoice', rowHeader: true, cell: f => f.doc_no },
  { key: 'customer', header: 'Customer', cell: f => f.customer },
  { key: 'date', header: 'Date', cell: f => f.doc_date },
  { key: 'reminder', header: 'Reminder', cell: f => <Text size="xs">{[...f.flags.map(k => FLAG[k] ?? k),
    ...(f.aato_unknown ? ['Turnover (AATO) unknown, so the e-invoice requirement is not assessed'] : [])].join(' · ')}</Text> },
];

function EntitySetting({ s, p, run, busy }: { s: EntitySettings; p: TaxMastersProps; busy: boolean; run: Run }) {
  const [f, setF] = useState({ state_code: s.state_code ?? '', gstin: s.gstin ?? '', aato_cr: s.aato_cr ?? '',
    udyam: s.udyam_registered == null ? '' : String(s.udyam_registered), ewb: s.ewb_threshold,
    tds: s.tds_194q_rate, tdsThreshold: s.tds_threshold, msme: String(s.msme_payment_days), months: String(s.export_realisation_months),
    regime: s.tax_regime, vat_number: s.vat_number ?? '' });
  const ro = !p.canTaxWrite;
  const gst = f.regime === 'GST_SELLER';
  const text = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value.trim() });
  return <form aria-label={`Tax settings for ${s.name}`} className="flex flex-col gap-4" onSubmit={e => { e.preventDefault();
    void run(() => send('PUT', `/tax/entity-settings/${s.legal_entity_id}`, p.workspace, p.csrf, { revision: s.revision, tax_regime: f.regime,
      vat_number: gst ? null : f.vat_number || null,
      state_code: gst ? f.state_code || null : null, gstin: gst ? f.gstin.toUpperCase() || null : null, aato_cr: f.aato_cr || null,
      udyam_registered: f.udyam === '' ? null : f.udyam === 'true', ewb_threshold: f.ewb || null, tds_194q_rate: f.tds || null,
      tds_threshold: f.tdsThreshold || null, msme_payment_days: Number(f.msme) || null, export_realisation_months: Number(f.months) || null })); }}>
    <Text weight="medium" size="md">{s.name} <Text tone="muted" size="xs">· {s.country}</Text></Text>
    <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Field label="Tax regime">{c => <Select {...c} disabled={ro} value={f.regime} onChange={e => setF({ ...f, regime: e.target.value as EntitySettings['tax_regime'] })}>
        {REGIMES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
      {!gst && <Field label="VAT number">{c => <Input {...c} maxLength={20} disabled={ro} value={f.vat_number} onChange={text('vat_number')} />}</Field>}
      {gst && <>
      <Field label="GST state code">{c => <Input {...c} pattern="^\d{2}$" disabled={ro} value={f.state_code} onChange={text('state_code')} />}</Field>
      <Field label="Entity GSTIN">{c => <Input {...c} pattern="^[0-9]{2}[A-Za-z0-9]{13}$" disabled={ro} value={f.gstin} onChange={text('gstin')} />}</Field>
      <Field label="AATO (₹ crore)">{c => <Input {...c} inputMode="decimal" pattern="^\d{1,8}(\.\d{1,4})?$" placeholder="Unknown" disabled={ro}
        value={f.aato_cr} onChange={text('aato_cr')} />}</Field>
      <Field label="Udyam registered">{c => <Select {...c} disabled={ro} value={f.udyam} onChange={e => setF({ ...f, udyam: e.target.value })}>
        <option value="">Unknown</option><option value="true">Yes</option><option value="false">No</option></Select>}</Field>
      <Field label="E-way bill threshold">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} disabled={ro} value={f.ewb} onChange={text('ewb')} />}</Field>
      <Field label="Buyer TDS rate">{c => <Input {...c} pattern={RATIO} disabled={ro} value={f.tds} onChange={text('tds')} />}</Field>
      <Field label="TDS threshold">{c => <Input {...c} inputMode="decimal" pattern={AMOUNT} disabled={ro} value={f.tdsThreshold} onChange={text('tdsThreshold')} />}</Field>
      <Field label="MSME payment days">{c => <Input {...c} inputMode="numeric" pattern="^\d{1,3}$" disabled={ro} value={f.msme} onChange={text('msme')} />}</Field>
      <Field label="Export realisation (months)">{c => <Input {...c} inputMode="numeric" pattern="^\d{1,2}$" disabled={ro} value={f.months} onChange={text('months')} />}</Field>
      </>}
      {p.canTaxWrite && <div><Button type="submit" variant="secondary" disabled={busy}>Save</Button></div>}
    </div>
  </form>;
}

export function TaxMasters(p: TaxMastersProps) {
  const off = p.preview || !p.workspace;
  const m = useApiGet<Masters>(off ? null : '/tax/masters', p.workspace, p.onSessionExpired);
  const flags = useApiGet<{ items: Flag[] }>(off ? null : '/tax/compliance-flags', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { m.retry(); flags.retry(); });
  const [rate, setRate] = useState({ hsn_code: '', gst_rate: '', effective_from: '', source_note: '' });
  const [vat, setVat] = useState({ legal_entity_id: '', code: '', rate: '', effective_from: '', source_note: '' });
  const [lut, setLut] = useState({ legal_entity_id: '', lut_ref: '', valid_from: '', valid_to: '' });
  const [series, setSeries] = useState({ legal_entity_id: '', fy: '', doc_type: 'invoice', prefix: '', pad_width: '5', numbering_mode: 'external' });
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const d = m.data;
  const entities = d?.settings ?? [];  // every active entity; its regime decides which masters apply (CC-002)
  const vatEntities = entities.filter(VAT);
  const firstEntity = entities[0]?.legal_entity_id ?? '';
  const firstVat = vatEntities[0]?.legal_entity_id ?? '';
  const approvable = (r: { checker_id: string | null; maker_id: string }) => !r.checker_id && p.canTaxApprove && r.maker_id !== d?.user_id;
  function proposeRate(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/tax/hsn-rates', p.workspace, p.csrf, rate)).then(ok => { if (ok) setRate({ hsn_code: '', gst_rate: '', effective_from: '', source_note: '' }); });
  }
  const rates: DataColumn<Rate>[] = [
    { key: 'hsn', header: 'HSN prefix', rowHeader: true, cell: r => <>{r.hsn_code}<Text block tone="muted" size="xs">{r.description ?? ''}</Text></> },
    { key: 'rate', header: 'Rate', align: 'right', cell: r => percent(r.gst_rate, 2) },
    { key: 'effective', header: 'Effective', cell: r => <Text size="xs">{r.effective_from} → {r.effective_to ?? 'open'}</Text> },
    { key: 'source', header: 'Source', cell: r => <Text size="xs">{r.source_note}</Text> },
    { key: 'people', header: 'Maker · checker', cell: r => <Text size="xs">{r.maker} · {r.checker ?? '—'}</Text> },
    { key: 'status', header: 'Status', cell: r => (r.checker_id ? <Badge tone="success" label="Approved" />
      : approvable(r)
        ? <Button variant="secondary" disabled={busy} aria-label={`Approve rate for HSN ${r.hsn_code}`}
          onClick={() => void run(() => send('POST', `/tax/hsn-rates/${r.id}/approve`, p.workspace, p.csrf, { revision: r.revision }))}>Approve</Button>
        : <Badge tone="warning" label="Pending approval" />) },
  ];
  const vatRates: DataColumn<VatRate>[] = [
    { key: 'code', header: 'Tax code', rowHeader: true, cell: r => <>{r.code}<Text block tone="muted" size="xs">{r.entity}{r.description ? ` · ${r.description}` : ''}</Text></> },
    { key: 'rate', header: 'Rate', align: 'right', cell: r => percent(r.rate, 2) },
    { key: 'effective', header: 'Effective', cell: r => <Text size="xs">{r.effective_from} → {r.effective_to ?? 'open'}</Text> },
    { key: 'source', header: 'Source', cell: r => <Text size="xs">{r.source_note}</Text> },
    { key: 'people', header: 'Maker · checker', cell: r => <Text size="xs">{r.maker} · {r.checker ?? '—'}</Text> },
    { key: 'status', header: 'Status', cell: r => (r.checker_id ? <Badge tone="success" label="Approved" />
      : approvable(r)
        ? <Button variant="secondary" disabled={busy} aria-label={`Approve VAT rate ${r.code} for ${r.entity}`}
          onClick={() => void run(() => send('POST', `/tax/vat-rates/${r.id}/approve`, p.workspace, p.csrf, { revision: r.revision }))}>Approve</Button>
        : <Badge tone="warning" label="Pending approval" />) },
  ];

  return <div className="flex flex-col gap-4">
    {(error || m.error || flags.error) && <ErrorState message={error || m.error || flags.error!}
      retry={error ? undefined : () => { m.retry(); flags.retry(); }} />}
    <Panel title="Entity tax settings" description="Not verified until your CA confirms them">
      <div className="flex flex-col gap-6">
        {m.loading && !d && <Text as="p" size="sm" tone="muted">Loading…</Text>}
        {d && !entities.length && <EmptyState title="No selling entity" detail="Add a legal entity in Account settings first." />}
        {entities.map(s => <EntitySetting key={`${s.legal_entity_id}:${s.revision}`} s={s} p={p} run={run} busy={busy} />)}
      </div>
    </Panel>
    {(vatEntities.length > 0 || (d?.vat_rates.length ?? 0) > 0) && <Panel title="VAT rates" flush
      description="One rate per entity and tax code, effective-dated; invoices of a VAT entity need an approved rate for every line's tax code">
      <DataTable caption="VAT rate master" columns={vatRates} rows={d?.vat_rates ?? []} rowKey={r => r.id} loading={m.loading && !d}
        empty={{ title: 'No VAT rates', detail: 'Add the standard rate (for example STD 0.20) and have a second person approve it.' }} />
      {p.canTaxWrite && vatEntities.length > 0 && <form aria-label="Propose VAT rate" className={FORM} onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/tax/vat-rates', p.workspace, p.csrf, { ...vat, legal_entity_id: vat.legal_entity_id || firstVat }))
          .then(ok => { if (ok) setVat({ ...vat, code: '', rate: '', source_note: '' }); }); }}>
        <Field label="Entity">{c => <Select {...c} value={vat.legal_entity_id || firstVat} onChange={e => setVat({ ...vat, legal_entity_id: e.target.value })}>
          {vatEntities.map(s => <option key={s.legal_entity_id} value={s.legal_entity_id}>{s.name}</option>)}</Select>}</Field>
        <Field label="Tax code">{c => <Input {...c} required pattern="^[A-Z0-9_]{1,16}$" placeholder="STD" value={vat.code}
          onChange={e => setVat({ ...vat, code: e.target.value.trim().toUpperCase() })} />}</Field>
        <Field label="VAT rate (0.20 = 20 %)">{c => <Input {...c} required pattern={RATIO} value={vat.rate} onChange={e => setVat({ ...vat, rate: e.target.value.trim() })} />}</Field>
        <Field label="Effective from">{c => <Input {...c} type="date" required value={vat.effective_from} onChange={e => setVat({ ...vat, effective_from: e.target.value })} />}</Field>
        <Field label="Source / note">{c => <Input {...c} required maxLength={300} value={vat.source_note} onChange={e => setVat({ ...vat, source_note: e.target.value })} />}</Field>
        <div><Button type="submit" variant="secondary" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Propose VAT rate</Button></div>
        <Text as="p" size="xs" tone="muted" className="lg:col-span-2">Not accountant-confirmed until the CA signs off the VAT treatment (CC-002).</Text>
      </form>}
    </Panel>}
    {entities.some(GST) && <Panel title="HSN GST rates" flush
      actions={p.canTaxWrite && <Button variant="secondary" disabled={busy}
        onClick={() => void run(() => send('POST', '/tax/hsn-rates/seed', p.workspace, p.csrf))}>Load suggested rates (unverified)</Button>}>
      <DataTable caption="GST rate master" columns={rates} rows={d?.rates ?? []} rowKey={r => r.id} loading={m.loading && !d}
        empty={{ title: 'No GST rates', detail: 'Invoices cannot be approved until a rate for their HSN is approved.' }} />
      {p.canTaxWrite && <form aria-label="Propose rate" className={FORM} onSubmit={proposeRate}>
        <Field label="HSN code">{c => <Input {...c} required pattern="^\d{4}(\d{2}){0,2}$" value={rate.hsn_code} onChange={e => setRate({ ...rate, hsn_code: e.target.value.trim() })} />}</Field>
        <Field label="Rate (0.18 = 18 %)">{c => <Input {...c} required pattern={RATIO} value={rate.gst_rate} onChange={e => setRate({ ...rate, gst_rate: e.target.value.trim() })} />}</Field>
        <Field label="Effective from">{c => <Input {...c} type="date" required value={rate.effective_from} onChange={e => setRate({ ...rate, effective_from: e.target.value })} />}</Field>
        <Field label="Notification / source">{c => <Input {...c} required maxLength={300} value={rate.source_note} onChange={e => setRate({ ...rate, source_note: e.target.value })} />}</Field>
        <div><Button type="submit" variant="secondary" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Propose rate</Button></div>
        <Text as="p" size="xs" tone="muted" className="lg:col-span-3">A rate is usable only after someone other than its maker approves it. Rates never overlap for one HSN code.</Text>
      </form>}
    </Panel>}
    <Panel title="Document number series" flush>
      <DataTable caption="Number series" columns={SERIES} rows={d?.series ?? []} rowKey={s => s.id}
        empty={{ title: 'No number series', detail: 'Posting needs a series for the entity and financial year.' }} />
      {p.canTaxWrite && <form aria-label="Add number series" className={FORM} onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/tax/doc-series', p.workspace, p.csrf, { ...series, legal_entity_id: series.legal_entity_id || firstEntity, pad_width: Number(series.pad_width) })); }}>
        <Field label="Entity">{c => <Select {...c} value={series.legal_entity_id || firstEntity} onChange={e => setSeries({ ...series, legal_entity_id: e.target.value })}>
          {entities.map(s => <option key={s.legal_entity_id} value={s.legal_entity_id}>{s.name}</option>)}</Select>}</Field>
        <Field label="Financial year">{c => <Input {...c} required placeholder="2026-27" pattern="^\d{4}-\d{2}$" value={series.fy} onChange={e => setSeries({ ...series, fy: e.target.value.trim() })} />}</Field>
        <Field label="Document">{c => <Select {...c} value={series.doc_type} onChange={e => setSeries({ ...series, doc_type: e.target.value })}>
          <option value="invoice">Invoice</option><option value="credit_note">Credit note</option></Select>}</Field>
        <Field label="Numbering">{c => <Select {...c} value={series.numbering_mode} onChange={e => setSeries({ ...series, numbering_mode: e.target.value })}>
          <option value="external">From accounting system</option><option value="internal">Automatic, gap-free</option></Select>}</Field>
        <Field label="Prefix">{c => <Input {...c} pattern="^[A-Za-z0-9/-]{0,15}$" value={series.prefix} onChange={e => setSeries({ ...series, prefix: e.target.value.trim() })} />}</Field>
        <Field label="Digits">{c => <Input {...c} inputMode="numeric" pattern="^([1-9]|10)$" value={series.pad_width} onChange={e => setSeries({ ...series, pad_width: e.target.value.trim() })} />}</Field>
        <div><Button type="submit" variant="secondary" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add series</Button></div>
      </form>}
    </Panel>
    {entities.some(GST) && <Panel title="LUT references (zero-rated supplies)" flush>
      <DataTable caption="Letters of undertaking" columns={LUTS} rows={d?.luts ?? []} rowKey={l => l.id}
        empty={{ title: 'No LUT recorded', detail: 'SEZ supplies under LUT need a LUT valid on the invoice date.' }} />
      {p.canTaxWrite && <form aria-label="Add LUT" className={FORM} onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/tax/lut', p.workspace, p.csrf, { ...lut, legal_entity_id: lut.legal_entity_id || firstEntity })); }}>
        <Field label="LUT reference">{c => <Input {...c} required maxLength={60} pattern="^[A-Za-z0-9/._-]+$" value={lut.lut_ref} onChange={e => setLut({ ...lut, lut_ref: e.target.value.trim() })} />}</Field>
        <Field label="Valid from">{c => <Input {...c} type="date" required value={lut.valid_from} onChange={e => setLut({ ...lut, valid_from: e.target.value })} />}</Field>
        <Field label="Valid to">{c => <Input {...c} type="date" required value={lut.valid_to} onChange={e => setLut({ ...lut, valid_to: e.target.value })} />}</Field>
        <div><Button type="submit" variant="secondary" disabled={busy} icon={<Plus size={16} aria-hidden="true" />}>Add LUT</Button></div>
      </form>}
    </Panel>}
    <Panel title="Compliance reminders" flush>
      <DataTable caption="Read-only compliance flags" columns={FLAGS} rows={flags.data?.items ?? []} rowKey={f => f.invoice_id}
        loading={flags.loading && !flags.data} empty={{ title: 'No reminders', detail: 'Posted invoices have their references recorded.' }} />
    </Panel>
    <Text as="p" size="xs" tone="muted">Records only: the app never generates an e-invoice (IRN) or e-way bill and never files GST returns.
      GST and VAT rates come from the approved rate masters above and are not CA-confirmed.</Text>
  </div>;
}
