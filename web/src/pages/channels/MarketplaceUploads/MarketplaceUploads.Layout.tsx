import { useState } from 'react';
import { Download, Upload } from 'lucide-react';
import { Badge, Button, Checkbox, Input, MoneyText, Select, Text, Textarea, When } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, Dialog, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { api, send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type {
  ImportResult, MarketplaceUploadsProps, Marketplace, PreviewRow, Reconciliation, ReconciliationItem, ReportType, UploadBatch, UploadsData,
} from './MarketplaceUploads.Types';

/* Marketplace uploads (SCR-138; WP-23, F-J06, REQ-186): manual Amazon / Walmart CSV files. validate_only
   writes nothing; commit is enabled only for the exact content, store and report type that validated
   cleanly. Any error blocks the whole file; identical records are skipped; a changed record under an
   existing source id is refused (IMPORT_CONFLICT). Undo needs users.manage. */
const BASE = '/marketplace-uploads';
const MAX_BYTES = 3 * 1024 * 1024;
const MAX_ROWS = 5000;
// ponytail: the uploads API carries no store timezone; the sibling import page (SCR-126) shows the same business zone.
const FALLBACK_TZ = 'Asia/Kolkata';  // only when a batch's store is no longer listed
const MARKETS: Record<Marketplace, string> = { amazon: 'Amazon', walmart: 'Walmart' };
const REPORTS: Record<ReportType, { label: string; guide: string }> = {
  orders: { label: 'Orders', guide: 'One row per order line. Gross and discounts exclude tax; tax is entered separately. COGS, shipping, ads and overhead are total costs for the line, not per unit. Blank costs mean unknown; enter 0 only when confirmed. Use fees_complete=no until all fee files are imported, then confirm fee coverage on the Orders batch in Import history. Use yes only for already-complete fees or verified zero fees; later fee uploads or undos invalidate that confirmation.' },
  refunds: { label: 'Refunds', guide: 'Import the original order first. Refund revenue and tax reversal are positive amounts. returned_quantity means units returned (resalable unless return_condition says UNSELLABLE or PENDING); cogs_reversal is a positive cost recovery, bounded by the original cost, for SELLABLE returns only. Use 0 for no-return refunds; leave blank for an unknown resalable-return cost.' },
  fees: { label: 'Fees', guide: 'Import the original order first. category is Marketplace or Advertising; files without category count as Marketplace. The Advertising category feeds the ad spend line, Real ACOS and TACOS. Descriptions never reclassify existing data. fee_amount is a positive expense or a negative reversal; reversals cannot exceed recorded charges. Use distinct fee_id values. Allocate account-level fees before uploading; tax recoverability is not inferred. Do not repeat costs already entered in shipping, ads or overhead. Fee uploads and undos invalidate previous fee-coverage confirmations for this account.' },
  settlements: { label: 'Settlements', guide: 'One row per bank deposit / settlement id. Deposits do not count as sales. Reconciliation sums only explicitly linked settlement_amount cash movements from Orders, Refunds and Fees. A balanced subset is not proof that the source statement is complete.' },
};
const RECON_STATE: Record<ReconciliationItem['state'], { label: string; tone: 'success' | 'warning' }> = {
  balanced: { label: 'Balanced linked movements', tone: 'success' },
  variance: { label: 'Variance to review', tone: 'warning' },
  no_linked_movements: { label: 'No linked movements', tone: 'warning' },
};
const PREVIEW_TONE = { new: 'success', duplicate: 'neutral', skipped: 'warning', error: 'danger' } as const;
const PREVIEW: DataColumn<PreviewRow>[] = [
  { key: 'row', header: 'File row', rowHeader: true, align: 'right', cell: r => r.row },
  { key: 'ref', header: 'Reference', cell: r => r.reference || '—' },
  { key: 'status', header: 'Result', cell: r => <Badge tone={PREVIEW_TONE[r.status]} label={r.status} /> },
  { key: 'reason', header: 'Reason', cell: r => r.reason },
];
const RECON: DataColumn<ReconciliationItem>[] = [
  { key: 'store', header: 'Marketplace / account', rowHeader: true, cell: r => `${MARKETS[r.channel]} / ${r.store_name}` },
  { key: 'settlement', header: 'Settlement / date', cell: r => <>{r.settlement_id}<Text block tone="muted" size="xs">{r.date}</Text></> },
  { key: 'deposit', header: 'Deposit', align: 'right', cell: r => <MoneyText value={r.deposit} /> },
  { key: 'linked', header: 'Linked cash movements', align: 'right',
    cell: r => <><MoneyText value={r.linked} /><Text block tone="muted" size="xs">{r.movement_count} linked rows</Text></> },
  { key: 'difference', header: 'Difference', align: 'right', cell: r => <MoneyText value={r.difference} /> },
  { key: 'state', header: 'State', cell: r => <Badge tone={RECON_STATE[r.state].tone} label={RECON_STATE[r.state].label} /> },
];

const csvCell = (v: string | number) => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v);
function saveText(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}
/** Client-side limits before any request: size, then row count (header excluded). */
function fileProblem(size: number, content: string) {
  if (size > MAX_BYTES) return 'The file is larger than 3 MB. Split it before uploading.';
  if (content.split(/\r?\n/).filter(l => l.trim()).length - 1 > MAX_ROWS) return 'The file has more than 5,000 rows. Split it before uploading.';
  return '';
}

export function MarketplaceUploads(p: MarketplaceUploadsProps) {
  const off = p.preview || !p.workspace;
  const data = useApiGet<UploadsData>(off ? null : BASE, p.workspace, p.onSessionExpired);
  const recon = useApiGet<Reconciliation>(off ? null : `${BASE}/reconciliation`, p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, () => { data.retry(); recon.retry(); });
  const [market, setMarket] = useState<Marketplace>('amazon');
  const [chosenStore, setChosenStore] = useState('');
  const [type, setType] = useState<ReportType>('orders');
  const [file, setFile] = useState({ name: '', content: '' });
  const [account, setAccount] = useState('');
  const [fileError, setFileError] = useState('');
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  const [feeBatch, setFeeBatch] = useState<UploadBatch | null>(null);
  const [undoBatch, setUndoBatch] = useState<UploadBatch | null>(null);
  const [note, setNote] = useState('');
  const [ack, setAck] = useState(false);
  if (p.preview) return <Panel title="Marketplace uploads"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to upload marketplace files" /></Panel>;

  const allStores = data.data?.stores ?? [];
  const stores = allStores.filter(s => s.channel === market);
  const selectedStore = stores.find(s => s.id === chosenStore) ?? stores[0];
  const store = selectedStore?.id ?? '';
  const tzOf = (storeId: string) => allStores.find(s => s.id === storeId)?.timezone ?? FALLBACK_TZ;
  const amazonOrders = market === 'amazon' && type === 'orders';
  const key = `${store}:${type}:${account}:${file.content}`;
  const clean = !!result?.can_commit && validated === key;
  const reset = () => { setResult(null); setValidated(''); };
  const go = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', BASE, p.workspace, p.csrf, { mode, store_id: store, report_type: type, file_name: file.name, content: file.content, ...(amazonOrders && account.trim() ? { account: account.trim() } : {}) });
    setResult(r);
    setValidated(mode === 'validate_only' && r.can_commit ? key : '');
  });
  const template = (example: boolean) => void run(async () => {
    const t = await api<{ file_name: string; content: string }>(`${BASE}/templates/${type}?example=${example}`, { headers: { 'X-Workspace-Id': p.workspace } });
    saveText(t.file_name, t.content);
  });
  const closeDialogs = () => { setFeeBatch(null); setUndoBatch(null); setNote(''); setAck(false); };
  const confirmFee = () => feeBatch && void run(async () => {
    await send('POST', `${BASE}/batches/${feeBatch.id}/fee-coverage`, p.workspace, p.csrf, { note: note.trim(), acknowledged: ack });
    closeDialogs();
  });
  const confirmUndo = () => undoBatch && void run(async () => {
    await send('POST', `${BASE}/batches/${undoBatch.id}/undo`, p.workspace, p.csrf);
    closeDialogs(); reset();
  });

  const HISTORY: DataColumn<UploadBatch>[] = [
    { key: 'batch', header: 'Batch / file', rowHeader: true, cell: b => <>{b.id.slice(0, 8)}<Text block tone="muted" size="xs">{b.file_name}</Text></> },
    { key: 'store', header: 'Marketplace / account', cell: b => <>{MARKETS[b.channel]}<Text block tone="muted" size="xs">{b.store_name}</Text></> },
    { key: 'report', header: 'Report / records', cell: b => `${REPORTS[b.report_type].label} · ${b.row_count} rows` },
    { key: 'created', header: 'Created / state', cell: b => <><When value={b.created_at} tz={tzOf(b.store_id)} /><Text block tone="muted" size="xs">{b.created_by}</Text>
      <span className="mt-1 flex flex-wrap gap-1"><Badge tone={b.status === 'committed' ? 'success' : 'neutral'} label={b.status} />
        {b.fee_coverage !== 'none' && <Badge tone={b.fee_coverage === 'current' ? 'success' : 'warning'} label={`Fee coverage ${b.fee_coverage}`} />}</span></> },
    { key: 'action', header: 'Action', cell: b => b.status !== 'committed' ? 'Retained for audit' : <span className="flex flex-wrap gap-2">
      {b.report_type === 'orders' && p.canWrite && <Button variant="secondary" disabled={busy} onClick={() => setFeeBatch(b)}>Confirm fee coverage</Button>}
      {p.isAdmin && <Button variant="secondary" disabled={busy} onClick={() => setUndoBatch(b)}>Undo batch</Button>}</span> },
  ];
  const errorCount = result?.errors.length ?? 0;  // the preview's error rows are the same rows, never counted twice

  return <div className="flex flex-col gap-4">
    <Notice tone="info">Manual marketplace files only. Amazon and Walmart accounts are not connected and no data is sent to Amazon or Walmart. Uploaded records enter reports once committed.</Notice>
    {!p.canWrite && <Notice tone="warning">Read only: uploading needs the costing write role and is not available in demo workspaces</Notice>}
    {(error || data.error) && <ErrorState message={error || data.error!} retry={error ? undefined : data.retry} />}

    <Panel title="1. Choose a report and upload" description={`Use the normalized template. Native Amazon / Walmart downloads are not accepted as-is; map the report columns into the template first.${selectedStore ? ` Amounts must be in ${selectedStore.currency}; other currencies are blocked.` : ''}`}>
      <div className="flex max-w-3xl flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Marketplace">{c => <Select {...c} value={market} onChange={e => { setMarket(e.target.value as Marketplace); setChosenStore(''); reset(); }}>
            {Object.entries(MARKETS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
          <Field label="Account / store" hint={stores.length ? undefined : `No ${MARKETS[market]} store yet. Create it under Stores & data sources first.`}>
            {c => <Select {...c} value={store} disabled={!stores.length} onChange={e => { setChosenStore(e.target.value); reset(); }}>
              {stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
          <Field label="Report type">{c => <Select {...c} value={type} onChange={e => { setType(e.target.value as ReportType); reset(); }}>
            {Object.entries(REPORTS).map(([v, r]) => <option key={v} value={v}>{r.label}</option>)}</Select>}</Field>
          <Field label="UTF-8 CSV or TSV file · maximum 3 MB / 5,000 rows" error={fileError || undefined}>{c => <Input {...c} type="file"
            accept=".csv,.tsv,text/csv,text/tab-separated-values" disabled={!p.canWrite} onChange={e => {
              const f = e.target.files?.[0]; if (!f) return;
              reset();
              if (f.size > MAX_BYTES) { setFile({ name: f.name, content: '' }); setFileError(fileProblem(f.size, '')); return; }
              void f.text().then(content => { setFile({ name: f.name, content }); setFileError(fileProblem(f.size, content)); });
            }} />}</Field>
          {amazonOrders && <Field label="Account value · only for Amazon's native All Orders report with an Account column">{c => <Input {...c} value={account} maxLength={50}
            placeholder="e.g. PWF" disabled={!p.canWrite} onChange={e => { setAccount(e.target.value); reset(); }} />}</Field>}
        </div>
        <Text as="p" size="md">{REPORTS[type].guide}</Text>
        {amazonOrders && <Text as="p" size="md">Amazon's native All Orders report is also accepted here: only shipped lines import (pending and cancelled lines wait for the next report), shipping charged to the buyer counts in sales, promotions are taken ex tax, costs stay blank and fees_complete is no. One seller account is one store, so enter the Account value when the file holds several.</Text>}
        {market === 'amazon' && <Text as="p" size="md">Amazon's monthly transaction report (Payments → Date range reports) is accepted for every report type: upload the same file once as orders, once as fees, once as refunds and once as settlements. Order lines, refund lines, selling / FBA fees, advertising (store-level, no order), adjustments and bank transfers are picked out per type; marketplace-withheld tax nets to zero.</Text>}
        <details>
          <summary><Text size="md" weight="medium">Settlement linkage and field definitions</Text></summary>
          <Text as="p" size="md">On each order, refund or fee, fill both settlement_id and settlement_amount only when the source explicitly identifies that cash movement; otherwise leave both blank. A positive settlement_amount increases the deposit, a negative one reduces it. This cash amount is independent of the profit expense amount. Refunds and fees use their own dates. Settlement deposits never enter sales, orders or profit.</Text>
          <Text as="p" size="md">These imports create no stock movements, customer identities, GST calculations or tax filings. Order ids are unique within marketplace + account + order + line. Keep the account consistent between files.</Text>
          <Text as="p" size="md">To correct a record, undo its dependent batches, then undo the original batch and re-import the corrected data. Order dates must be consistent across all lines of an order.</Text>
        </details>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy} icon={<Download size={16} aria-hidden="true" />} onClick={() => template(false)}>Download blank template</Button>
          <Button variant="secondary" disabled={busy} icon={<Download size={16} aria-hidden="true" />} onClick={() => template(true)}>Download example file</Button>
          <Button disabled={busy || !p.canWrite || !store || !file.content || !!fileError} onClick={() => go('validate_only')}>Validate file</Button>
        </div>
      </div>
    </Panel>

    {result && <Panel title="2. Review before import" flush
      footer="Any error blocks the entire file. Identical records are skipped; changed records under an existing id are blocked. No partial import.">
      <div className="flex flex-col gap-3 px-4 pt-4 sm:px-5">
        <Text as="p" size="md"><strong>{file.name}</strong> · {MARKETS[market]} / {stores.find(s => s.id === store)?.name} · {REPORTS[type].label}
          {result.batch_id && <> · <Badge tone="success" label="committed" /></>}</Text>
        <div className="flex flex-wrap gap-2">
          <Badge tone="success" label={`${result.new_count} new`} />
          <Badge tone="neutral" label={`${result.duplicate_count} duplicates skipped`} />
          <Badge tone={errorCount ? 'danger' : 'neutral'} label={`${errorCount} errors`} />
        </div>
        {result.errors.map((e, i) => <Notice key={i} tone="danger">Row {e.row}, {e.field}: {e.message}</Notice>)}
        {result.warnings.map((w, i) => <Notice key={i} tone="warning">{w}</Notice>)}
      </div>
      <DataTable caption="Validation preview" columns={PREVIEW} rows={result.preview} rowKey={r => String(r.row)} className="mt-4" paginate={false} />
      {result.rows > result.preview.length && <Text as="p" tone="muted" className="mx-4 my-3 sm:mx-5">Preview shows the first {result.preview.length} of {result.rows} rows. All rows were validated; download the validation results to see every row.</Text>}
      <div className="flex flex-wrap gap-2 px-4 pb-4 pt-3 sm:px-5">
        <Button variant="secondary" icon={<Download size={16} aria-hidden="true" />} onClick={() => saveText(`validation-${file.name || 'file'}.csv`,
          [['row', 'reference', 'status', 'reason'], ...result.preview.map(r => [r.row, r.reference, r.status, r.reason])].map(r => r.map(csvCell).join(',')).join('\n'))}>Download validation results</Button>
        <Button disabled={busy || !clean || !p.canWrite} icon={<Upload size={16} aria-hidden="true" />} onClick={() => go('commit')}>Commit validated rows</Button>
      </div>
    </Panel>}

    <Panel title="3. Import history" flush footer={`${data.data?.summary.active_records ?? 0} active source records. Undo removes the batch from reporting and keeps the audit record; only administrators may undo a batch. After uploading all fees, confirm fee coverage for each Orders batch; any later fee upload or fee undo requires confirmation again.`}>
      <DataTable caption="Import batches" columns={HISTORY} rows={data.data?.batches ?? []} rowKey={b => b.id} loading={data.loading && !data.data}
        empty={{ title: 'No uploads yet', detail: 'Validated files you commit appear here.' }} />
    </Panel>

    <Panel title="4. Settlement reconciliation" flush footer={`${recon.data?.unlinked_records ?? 0} records have no settlement link. Review statement completeness and unlinked adjustments even when a deposit balances.`}>
      {recon.error && <ErrorState message={recon.error} retry={recon.retry} />}
      <DataTable caption="Settlement reconciliation" columns={RECON} rows={recon.data?.items ?? []} rowKey={r => `${r.channel}:${r.store_name}:${r.settlement_id}`}
        loading={recon.loading && !recon.data} empty={{ title: 'No settlements uploaded', detail: 'Upload a Settlements file to reconcile deposits against linked cash movements.' }} />
    </Panel>

    {feeBatch && <Dialog open title="Confirm fee coverage" onClose={closeDialogs}>
      <form className="flex flex-col gap-4 px-5 pb-5 pt-2" onSubmit={e => { e.preventDefault(); confirmFee(); }}>
        <Text as="p" size="md">Orders batch <strong>{feeBatch.file_name}</strong> has {feeBatch.row_count} order lines for {MARKETS[feeBatch.channel]} / {feeBatch.store_name}.</Text>
        <Text as="p" size="md" tone="muted">This records your completeness attestation, not an automated check of the marketplace statement. It changes no source rows or fee amounts. Any later fee upload or undo for this account supersedes it.</Text>
        {error && <Notice tone="danger">{error}</Notice>}
        <Checkbox checked={ack} onChange={e => setAck(e.target.checked)} label="I checked the source statements and imported all fees for these orders, or verified that no fees apply." />
        <Field label="Reconciliation note · 8–1000 characters">{c => <Textarea {...c} rows={3} minLength={8} maxLength={1000} value={note} onChange={e => setNote(e.target.value)}
          placeholder="Statement period and how completeness was checked" />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={busy} disabled={!ack || note.trim().length < 8}>Confirm coverage</Button>
          <Button variant="ghost" onClick={closeDialogs}>Cancel</Button>
        </div>
      </form>
    </Dialog>}
    {undoBatch && <Dialog open title="Undo marketplace import" onClose={closeDialogs}>
      <div className="flex flex-col gap-4 px-5 pb-5 pt-2">
        <Text as="p" size="md">This removes <strong>{undoBatch.file_name}</strong> ({REPORTS[undoBatch.report_type].label}, {undoBatch.row_count} rows) from everyone's reporting and keeps its audit history. Dependent refund or fee batches must be undone first.</Text>
        {error && <Notice tone="danger">{error}</Notice>}
        <div className="flex flex-wrap gap-2">
          <Button variant="danger" loading={busy} onClick={confirmUndo}>Confirm undo</Button>
          <Button variant="ghost" onClick={closeDialogs}>Keep batch</Button>
        </div>
      </div>
    </Dialog>}
  </div>;
}
