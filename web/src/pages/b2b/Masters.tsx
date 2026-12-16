import { useState, type FormEvent } from 'react';
import { Plus, Upload } from 'lucide-react';
import { EmptyState, ErrorState, StatusBadge } from '../../components/ui';
import { When } from '../../components/ui/When';
import { send } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { percent } from '../../utils/format';
import { useRunner } from '../../hooks/useRunner';
import { AMOUNT, Preview, RecordOnly, type B2BProps } from './B2B';

/* Tax masters (SCR-128; REQ-113) and B2B import (SCR-126; REQ-109). Rates, thresholds and
   settings are configurable data labelled UNVERIFIED until the CA confirms them. */
interface TaxProps extends B2BProps { canTaxWrite: boolean; canTaxApprove: boolean }
interface Masters {
  user_id: string;
  rates: { id: string; hsn_code: string; description: string | null; gst_rate: string; effective_from: string; effective_to: string | null;
    source_note: string; maker_id: string; checker_id: string | null; maker: string; checker: string | null; revision: number }[];
  settings: { legal_entity_id: string; name: string; country: string; state_code: string | null; gstin: string | null; aato_cr: string | null;
    udyam_registered: boolean | null; ewb_threshold: string; tds_194q_rate: string; tds_threshold: string; msme_payment_days: number;
    export_realisation_months: number; revision: number | null }[];
  luts: { id: string; entity: string; fy: string; lut_ref: string; valid_from: string; valid_to: string }[];
  series: { id: string; entity: string; fy: string; doc_type: string; prefix: string; pad_width: number; next_no: number; numbering_mode: string }[];
}
interface Flag { invoice_id: string; doc_no: string; doc_date: string; customer: string; flags: string[]; aato_unknown: boolean }
const FLAG: Record<string, string> = { irn_missing: 'IRN not recorded', irn_late: 'IRN past 30 days', ewb_missing: 'E-way bill not recorded', hsn_digits_short: 'HSN digits short' };

function EntitySetting({ s, p, run, busy }: { s: Masters['settings'][number]; p: TaxProps; busy: boolean; run: (a: () => Promise<unknown>) => Promise<boolean> }) {
  const [f, setF] = useState({ state_code: s.state_code ?? '', gstin: s.gstin ?? '', aato_cr: s.aato_cr ?? '', udyam: s.udyam_registered == null ? '' : String(s.udyam_registered), ewb: s.ewb_threshold,
    tds: s.tds_194q_rate, tdsThreshold: s.tds_threshold, msme: String(s.msme_payment_days), months: String(s.export_realisation_months) });
  return <form className="batch-form b2b-line" aria-label={`Tax settings for ${s.name}`} onSubmit={e => { e.preventDefault();
    void run(() => send('PUT', `/tax/entity-settings/${s.legal_entity_id}`, p.workspace, p.csrf, { revision: s.revision,
      state_code: f.state_code || null, gstin: f.gstin.toUpperCase() || null, aato_cr: f.aato_cr || null,
      udyam_registered: f.udyam === '' ? null : f.udyam === 'true', ewb_threshold: f.ewb || null, tds_194q_rate: f.tds || null,
      tds_threshold: f.tdsThreshold || null, msme_payment_days: Number(f.msme) || null, export_realisation_months: Number(f.months) || null })); }}>
    <strong className="b2b-entity">{s.name}</strong>
    <label className="topbar-field"><span>GST state code</span><input pattern="^\d{2}$" disabled={!p.canTaxWrite} value={f.state_code} onChange={e => setF({ ...f, state_code: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Entity GSTIN</span><input pattern="^[0-9]{2}[A-Za-z0-9]{13}$" disabled={!p.canTaxWrite} value={f.gstin} onChange={e => setF({ ...f, gstin: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>AATO (₹ crore)</span><input inputMode="decimal" pattern="^\d{1,8}(\.\d{1,4})?$" placeholder="Unknown" disabled={!p.canTaxWrite}
      value={f.aato_cr} onChange={e => setF({ ...f, aato_cr: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Udyam registered</span><select disabled={!p.canTaxWrite} value={f.udyam} onChange={e => setF({ ...f, udyam: e.target.value })}>
      <option value="">Unknown</option><option value="true">Yes</option><option value="false">No</option></select></label>
    <label className="topbar-field"><span>E-way bill threshold</span><input inputMode="decimal" pattern={AMOUNT} disabled={!p.canTaxWrite} value={f.ewb} onChange={e => setF({ ...f, ewb: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Buyer TDS rate</span><input pattern="^(0(\.\d{1,6})?|1(\.0{1,6})?)$" disabled={!p.canTaxWrite} value={f.tds} onChange={e => setF({ ...f, tds: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>TDS threshold</span><input inputMode="decimal" pattern={AMOUNT} disabled={!p.canTaxWrite} value={f.tdsThreshold} onChange={e => setF({ ...f, tdsThreshold: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>MSME payment days</span><input inputMode="numeric" pattern="^\d{1,3}$" disabled={!p.canTaxWrite} value={f.msme} onChange={e => setF({ ...f, msme: e.target.value.trim() })} /></label>
    <label className="topbar-field"><span>Export realisation (months)</span><input inputMode="numeric" pattern="^\d{1,2}$" disabled={!p.canTaxWrite} value={f.months} onChange={e => setF({ ...f, months: e.target.value.trim() })} /></label>
    {p.canTaxWrite && <button type="submit" className="secondary-button" disabled={busy}>Save</button>}
  </form>;
}

export function TaxMasters(p: TaxProps) {
  const m = useApiGet<Masters>(p.preview || !p.workspace ? null : '/tax/masters', p.workspace, p.onSessionExpired);
  const flags = useApiGet<{ items: Flag[] }>(p.preview || !p.workspace ? null : '/tax/compliance-flags', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { m.retry(); flags.retry(); });
  const [rate, setRate] = useState({ hsn_code: '', gst_rate: '', effective_from: '', source_note: '' });
  const [lut, setLut] = useState({ legal_entity_id: '', lut_ref: '', valid_from: '', valid_to: '' });
  const [series, setSeries] = useState({ legal_entity_id: '', fy: '', doc_type: 'invoice', prefix: '', pad_width: '5', numbering_mode: 'external' });
  if (p.preview) return <Preview />;
  const d = m.data;
  const entities = (d?.settings ?? []).filter(s => ['IN', 'India'].includes(s.country));  // GST applies to Indian entities only
  const firstEntity = entities[0]?.legal_entity_id ?? '';
  function proposeRate(e: FormEvent) {
    e.preventDefault();
    void run(() => send('POST', '/tax/hsn-rates', p.workspace, p.csrf, rate)).then(ok => { if (ok) setRate({ hsn_code: '', gst_rate: '', effective_from: '', source_note: '' }); });
  }
  return <>
    {(error || m.error) && <ErrorState message={error || m.error!} />}
    <section className="panel" aria-label="Entity tax settings"><div className="table-toolbar"><h2 className="panel-title">Entity tax settings</h2>
      <span className="tiny muted">UNVERIFIED until your CA confirms them</span></div>
      {entities.map(s => <EntitySetting key={`${s.legal_entity_id}:${s.revision}`} s={s} p={p} run={run} busy={busy} />)}
    </section>
    <section className="panel data-table b2b-table" aria-label="HSN GST rates">
      <div className="table-toolbar"><h2 className="panel-title">HSN GST rates</h2>
        {p.canTaxWrite && <button type="button" className="secondary-button" disabled={busy}
          onClick={() => void run(() => send('POST', '/tax/hsn-rates/seed', p.workspace, p.csrf))}>Load suggested rates (unverified)</button>}</div>
      <div className="table-scroll"><table><caption className="sr-only">GST rate master</caption>
        <thead><tr><th scope="col">HSN prefix</th><th scope="col" className="numeric">Rate</th><th scope="col">Effective</th>
          <th scope="col">Source</th><th scope="col">Maker · checker</th><th scope="col">Status</th></tr></thead>
        <tbody>{(d?.rates ?? []).map(r => <tr key={r.id}>
          <th scope="row">{r.hsn_code}<span className="tiny muted block">{r.description ?? ''}</span></th>
          <td className="numeric">{percent(r.gst_rate, 2)}</td><td className="tiny">{r.effective_from} → {r.effective_to ?? 'open'}</td>
          <td className="tiny">{r.source_note}</td><td className="tiny">{r.maker} · {r.checker ?? '—'}</td>
          <td>{r.checker_id ? <StatusBadge tone="success" label="Approved" /> : p.canTaxApprove && r.maker_id !== d?.user_id
            ? <button type="button" className="primary-button" disabled={busy} aria-label={`Approve rate for HSN ${r.hsn_code}`}
              onClick={() => void run(() => send('POST', `/tax/hsn-rates/${r.id}/approve`, p.workspace, p.csrf, { revision: r.revision }))}>Approve</button>
            : <StatusBadge tone="warning" label="Pending approval" />}</td></tr>)}
          {!m.loading && !d?.rates.length && <tr><td colSpan={6}><EmptyState title="No GST rates" detail="Invoices cannot be approved until a rate for their HSN is approved." /></td></tr>}
        </tbody></table></div>
      {p.canTaxWrite && <form className="batch-form" onSubmit={proposeRate} aria-label="Propose rate">
        <label className="topbar-field"><span>HSN code</span><input required pattern="^\d{4}(\d{2}){0,2}$" value={rate.hsn_code} onChange={e => setRate({ ...rate, hsn_code: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Rate (0.18 = 18 %)</span><input required pattern="^(0(\.\d{1,6})?|1(\.0{1,6})?)$" value={rate.gst_rate} onChange={e => setRate({ ...rate, gst_rate: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Effective from</span><input type="date" required value={rate.effective_from} onChange={e => setRate({ ...rate, effective_from: e.target.value })} /></label>
        <label className="topbar-field wide-field"><span>Notification / source</span><input required maxLength={300} value={rate.source_note} onChange={e => setRate({ ...rate, source_note: e.target.value })} /></label>
        <button type="submit" className="primary-button" disabled={busy}><Plus size={16} aria-hidden="true" />Propose rate</button>
        <p className="tiny muted">A rate is usable only after someone other than its maker approves it. Rates never overlap for one HSN code.</p>
      </form>}
    </section>
    <section className="panel data-table b2b-table" aria-label="Document number series">
      <div className="table-toolbar"><h2 className="panel-title">Document number series</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Number series</caption>
        <thead><tr><th scope="col">Entity · FY</th><th scope="col">Document</th><th scope="col">Numbering</th><th scope="col">Next</th></tr></thead>
        <tbody>{(d?.series ?? []).map(s => <tr key={s.id}><th scope="row">{s.entity} · {s.fy}</th><td>{s.doc_type.replace('_', ' ')}</td>
          <td>{s.numbering_mode === 'internal' ? `Automatic, gap-free (${s.prefix}…)` : 'Number from your accounting system'}</td>
          <td className="tiny">{s.numbering_mode === 'internal' ? `${s.prefix}${String(s.next_no).padStart(s.pad_width, '0')}` : 'Entered at posting'}</td></tr>)}
          {!d?.series.length && <tr><td colSpan={4}><EmptyState title="No number series" detail="Posting needs a series for the entity and financial year." /></td></tr>}
        </tbody></table></div>
      {p.canTaxWrite && <form className="batch-form" aria-label="Add number series" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/tax/doc-series', p.workspace, p.csrf, { ...series, legal_entity_id: series.legal_entity_id || firstEntity, pad_width: Number(series.pad_width) })); }}>
        <label className="topbar-field"><span>Entity</span><select value={series.legal_entity_id || firstEntity} onChange={e => setSeries({ ...series, legal_entity_id: e.target.value })}>
          {entities.map(s => <option key={s.legal_entity_id} value={s.legal_entity_id}>{s.name}</option>)}</select></label>
        <label className="topbar-field"><span>Financial year</span><input required placeholder="2026-27" pattern="^\d{4}-\d{2}$" value={series.fy} onChange={e => setSeries({ ...series, fy: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Document</span><select value={series.doc_type} onChange={e => setSeries({ ...series, doc_type: e.target.value })}>
          <option value="invoice">Invoice</option><option value="credit_note">Credit note</option></select></label>
        <label className="topbar-field"><span>Numbering</span><select value={series.numbering_mode} onChange={e => setSeries({ ...series, numbering_mode: e.target.value })}>
          <option value="external">From accounting system</option><option value="internal">Automatic, gap-free</option></select></label>
        <label className="topbar-field"><span>Prefix</span><input pattern="^[A-Za-z0-9/-]{0,15}$" value={series.prefix} onChange={e => setSeries({ ...series, prefix: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Digits</span><input inputMode="numeric" pattern="^([1-9]|10)$" value={series.pad_width} onChange={e => setSeries({ ...series, pad_width: e.target.value.trim() })} /></label>
        <button type="submit" className="secondary-button" disabled={busy}>Add series</button>
      </form>}
    </section>
    <section className="panel data-table b2b-table" aria-label="LUT references">
      <div className="table-toolbar"><h2 className="panel-title">LUT references (zero-rated supplies)</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Letters of undertaking</caption>
        <thead><tr><th scope="col">Reference</th><th scope="col">Entity</th><th scope="col">FY</th><th scope="col">Valid</th></tr></thead>
        <tbody>{(d?.luts ?? []).map(l => <tr key={l.id}><th scope="row">{l.lut_ref}</th><td>{l.entity}</td><td>{l.fy}</td><td className="tiny">{l.valid_from} → {l.valid_to}</td></tr>)}
          {!d?.luts.length && <tr><td colSpan={4}><EmptyState title="No LUT recorded" detail="SEZ supplies under LUT need a LUT valid on the invoice date." /></td></tr>}
        </tbody></table></div>
      {p.canTaxWrite && <form className="batch-form" aria-label="Add LUT" onSubmit={e => { e.preventDefault();
        void run(() => send('POST', '/tax/lut', p.workspace, p.csrf, { ...lut, legal_entity_id: lut.legal_entity_id || firstEntity })); }}>
        <label className="topbar-field"><span>LUT reference</span><input required maxLength={60} pattern="^[A-Za-z0-9/._-]+$" value={lut.lut_ref} onChange={e => setLut({ ...lut, lut_ref: e.target.value.trim() })} /></label>
        <label className="topbar-field"><span>Valid from</span><input type="date" required value={lut.valid_from} onChange={e => setLut({ ...lut, valid_from: e.target.value })} /></label>
        <label className="topbar-field"><span>Valid to</span><input type="date" required value={lut.valid_to} onChange={e => setLut({ ...lut, valid_to: e.target.value })} /></label>
        <button type="submit" className="secondary-button" disabled={busy}>Add LUT</button>
      </form>}
    </section>
    <section className="panel data-table b2b-table" aria-label="Compliance reminders">
      <div className="table-toolbar"><h2 className="panel-title">Compliance reminders</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Read-only compliance flags</caption>
        <thead><tr><th scope="col">Invoice</th><th scope="col">Customer</th><th scope="col">Date</th><th scope="col">Reminder</th></tr></thead>
        <tbody>{(flags.data?.items ?? []).map(f => <tr key={f.invoice_id}><th scope="row">{f.doc_no}</th><td>{f.customer}</td><td>{f.doc_date}</td>
          <td className="tiny">{[...f.flags.map(k => FLAG[k] ?? k), ...(f.aato_unknown ? ['Turnover (AATO) unknown, so the e-invoice requirement is not assessed'] : [])].join(' · ')}</td></tr>)}
          {!flags.loading && !flags.data?.items.length && <tr><td colSpan={4}><EmptyState title="No reminders" detail="Posted invoices have their references recorded." /></td></tr>}
        </tbody></table></div>
    </section>
    <RecordOnly />
  </>;
}

interface ImportResult { rows: number; documents: number; errors: { row: number; field: string; code: string; message: string }[];
  duplicates: { invoice_key: string; external_ref: string; source: string }[]; already_committed?: boolean }

export function B2BImport(p: B2BProps) {
  const history = useApiGet<{ items: { id: string; file_name: string; row_count: number; documents: number; status: string; created_at: string }[]; template: string }>(
    p.preview || !p.workspace ? null : '/b2b/import', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, history.retry);
  const [file, setFile] = useState({ name: 'invoices.csv', content: '' });
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  if (p.preview) return <Preview />;
  const go = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', '/b2b/import', p.workspace, p.csrf, { mode, file_name: file.name, content: file.content });
    setResult(r);
    setValidated(mode === 'validate_only' && !r.errors.length && !r.duplicates.length ? file.content : '');
  });
  const clean = validated !== '' && validated === file.content;
  return <>
    {error && <ErrorState message={error} />}
    <section className="panel batch-form" aria-label="Import invoices">
      <h2 className="panel-title">Import invoice drafts (CSV)</h2>
      <label className="topbar-field wide-field"><span>CSV file</span><input type="file" accept=".csv,text/csv" disabled={!p.canWrite}
        onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ name: f.name, content }); setResult(null); }); }} /></label>
      <label className="topbar-field wide-field"><span>CSV content</span><textarea rows={6} disabled={!p.canWrite} value={file.content}
        onChange={e => { setFile({ ...file, content: e.target.value }); setResult(null); }} placeholder={history.data?.template} /></label>
      <button type="button" className="secondary-button" disabled={busy || !p.canWrite || !file.content} onClick={() => go('validate_only')}>Validate rows</button>
      <button type="button" className="primary-button" disabled={busy || !clean} onClick={() => go('commit')}><Upload size={16} aria-hidden="true" />Create drafts</button>
      <p className="tiny muted">Validation checks every row and writes nothing. Creating drafts repeats the same checks and only makes drafts;
        each still needs approval and posting by a checker. The same file is never imported twice. Cells starting with = + or @ are refused.</p>
    </section>
    {result && <section className="panel data-table b2b-table" aria-label="Validation result" role="status">
      <div className="table-toolbar"><h2 className="panel-title">{result.already_committed ? 'Already imported earlier' :
        `${result.rows} rows · ${result.documents} invoices · ${result.errors.length} errors · ${result.duplicates.length} duplicates`}</h2></div>
      {(result.errors.length > 0 || result.duplicates.length > 0) && <div className="table-scroll"><table><caption className="sr-only">Problems</caption>
        <thead><tr><th scope="col">Row / invoice</th><th scope="col">Field</th><th scope="col">Problem</th></tr></thead>
        <tbody>{result.errors.map((e, i) => <tr key={`e${i}`}><th scope="row">Row {e.row}</th><td>{e.field}</td><td>{e.message}</td></tr>)}
          {result.duplicates.map((d, i) => <tr key={`d${i}`}><th scope="row">{d.invoice_key}</th><td>external_ref</td>
            <td>{d.external_ref} already exists as a {d.source.replace(/_/g, ' ')}; a sale is never counted twice</td></tr>)}</tbody></table></div>}
    </section>}
    <section className="panel data-table b2b-table" aria-label="Import history">
      <div className="table-toolbar"><h2 className="panel-title">Import history</h2></div>
      <div className="table-scroll"><table><caption className="sr-only">Committed imports</caption>
        <thead><tr><th scope="col">File</th><th scope="col" className="numeric">Rows</th><th scope="col" className="numeric">Drafts</th><th scope="col">Imported</th></tr></thead>
        <tbody>{(history.data?.items ?? []).map(h => <tr key={h.id}><th scope="row">{h.file_name}</th><td className="numeric">{h.row_count}</td>
          <td className="numeric">{h.documents}</td><td className="tiny"><When value={h.created_at} tz="Asia/Kolkata" /></td></tr>)}
          {!history.data?.items.length && <tr><td colSpan={4}><EmptyState title="No imports yet" detail="Validated files you import appear here." /></td></tr>}
        </tbody></table></div>
    </section>
  </>;
}
