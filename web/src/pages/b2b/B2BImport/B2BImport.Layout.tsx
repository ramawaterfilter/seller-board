import { useState } from 'react';
import { Upload } from 'lucide-react';
import { Button, Input, Select, Textarea, When } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { B2BImportProps, ImportedFile, ImportResult } from './B2BImport.Types';

/* B2B import (SCR-126; REQ-109, REQ-106): validate_only writes nothing; commit is enabled only for
   content that validated cleanly. Invoice files only ever create drafts (approval and posting stay
   with a checker); price-list files create lists and put ex-tax tiers for one selling entity.
   CC-002: the owner's dealer sheet (Dealer Name, Invioce Number, Date, ..., Total, Currency) is
   accepted for invoices of a VAT entity; it needs the entity, a warehouse and a tax code. */
type Entity = { id: string; name: string; b2b_store_id: string | null; tax_regime?: string; b2b_currency?: string | null; b2b_timezone?: string | null };
type Kind = 'invoices' | 'prices';
const KINDS: Record<Kind, { path: string; title: string; commit: string; footer: string; count: string }> = {
  invoices: { path: '/b2b/import', title: 'Import invoice drafts (CSV)', commit: 'Create drafts', count: 'Drafts',
    footer: 'Validation checks every row and writes nothing. Creating drafts repeats the same checks and only makes drafts; each still needs approval and posting by a checker. The same file is never imported twice. Cells starting with = + or @ are refused. A VAT entity\'s dealer sheet (Dealer Name, Invioce Number, Date, Month, SKU, Category, Selling Price, Quantity, Total, Currency) is accepted as is: the invoice number carries down to the rows under it, "Shipping Charges" rows become freight, prices are before VAT, and the warehouse and tax code below fill in what the sheet lacks.' },
  prices: { path: '/b2b/price-lists/import', title: 'Import price lists (CSV)', commit: 'Import prices', count: 'Prices',
    footer: 'Prices are before GST. A row replaces the price with the same list, SKU, minimum quantity and start date; a new list code creates the list (it needs a name). Maximum discount is a fraction, e.g. 0.05. Validation writes nothing; the same file is never imported twice. Up to 5,000 rows; cells starting with = + or @ are refused.' },
};
interface Problem { key: string; where: string; field: string; message: string }
const PROBLEMS: DataColumn<Problem>[] = [
  { key: 'where', header: 'Row / invoice', rowHeader: true, cell: e => e.where },
  { key: 'field', header: 'Field', cell: e => e.field },
  { key: 'message', header: 'Problem', cell: e => e.message },
];
const historyColumns = (count: string, tz: string): DataColumn<ImportedFile>[] => [
  { key: 'file', header: 'File', rowHeader: true, cell: h => h.file_name },
  { key: 'rows', header: 'Rows', align: 'right', cell: h => h.row_count },
  { key: 'count', header: count, align: 'right', cell: h => h.documents },
  { key: 'imported', header: 'Imported', cell: h => <When value={h.created_at} tz={tz} /> },
];

function summary(r: ImportResult) {
  if (r.already_committed) return 'Already imported earlier';
  if (r.documents === undefined) return `${r.rows} rows · ${r.valid_rows} valid prices · ${r.lists_created} new lists · ${r.replaced} prices replaced · ${r.errors.length} errors`;
  return `${r.rows} rows · ${r.documents} invoices · ${r.errors.length} errors · ${(r.duplicates ?? []).length} duplicates`;
}

export function B2BImport(p: B2BImportProps) {
  const [kind, setKind] = useState<Kind>('invoices');
  const k = KINDS[kind];
  const off = p.preview || !p.workspace;
  const history = useApiGet<{ items: ImportedFile[]; template: string }>(off ? null : k.path, p.workspace, p.onSessionExpired);
  const lk = useApiGet<{ entities: Entity[]; warehouses: { id: string; code: string; name: string }[] }>(off ? null : '/b2b/lookups', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, history.retry);
  const [file, setFile] = useState({ name: 'invoices.csv', content: '' });
  const [chosen, setChosen] = useState('');
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  const [defaults, setDefaults] = useState({ warehouse_code: '', tax_code: 'STD' });
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const entities = lk.data?.entities ?? [];
  const entity = chosen || entities.find(e => e.b2b_store_id)?.id || entities[0]?.id || '';
  const ent = entities.find(e => e.id === entity);
  const vat = ent?.tax_regime === 'VAT_SELLER';
  const tz = ent?.b2b_timezone || 'Asia/Kolkata';
  const warehouse = defaults.warehouse_code || lk.data?.warehouses[0]?.code || '';
  // The entity always goes with the file: customer codes are unique per entity, so it decides which customer a
  // code means. Warehouse and tax code are sent for a VAT entity only (the dealer sheet has neither column).
  const extra = vat && kind === 'invoices' ? { legal_entity_id: entity, warehouse_code: warehouse, tax_code: defaults.tax_code }
    : { legal_entity_id: entity };
  const stamp = `${kind}:${entity}:${JSON.stringify(extra)}:${file.content}`;
  const go = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', k.path, p.workspace, p.csrf, { mode, file_name: file.name, content: file.content, ...extra });
    setResult(r);
    setValidated(mode === 'validate_only' && !r.errors.length && !(r.duplicates ?? []).length ? stamp : '');
  });
  const reset = () => { setResult(null); setValidated(''); };
  const clean = validated !== '' && validated === stamp;
  const problems: Problem[] = result ? [
    ...result.errors.map((e, i) => ({ key: `e${i}`, where: `Row ${e.row}`, field: e.field, message: e.message })),
    ...(result.duplicates ?? []).map((d, i) => ({ key: `d${i}`, where: d.invoice_key, field: 'external_ref',
      message: `${d.external_ref} already exists as a ${d.source.replace(/_/g, ' ')}; a sale is never counted twice` })),
  ] : [];

  return <div className="flex flex-col gap-4">
    {!p.canWrite && <Notice tone="warning">Read only: changes on this screen need the B2B maker role and are not available in demo workspaces</Notice>}
    {(error || history.error) && <ErrorState message={error || history.error!} retry={error ? undefined : history.retry} />}
    <Panel title={k.title} footer={k.footer}>
      <div className="flex max-w-3xl flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="What to import">{c => <Select {...c} value={kind} onChange={e => { setKind(e.target.value as Kind); reset(); }}>
            <option value="invoices">Invoice drafts</option><option value="prices">Price lists</option></Select>}</Field>
          <Field label="Selling entity" hint={kind === 'invoices' && !vat ? 'Template files name the customer by its code within this entity' : undefined}>
            {c => <Select {...c} value={entity} onChange={e => { setChosen(e.target.value); reset(); }}>
            {entities.map(e => <option key={e.id} value={e.id}>{e.name}</option>)}</Select>}</Field>
          {kind === 'invoices' && vat && <>
            <Field label="Warehouse (dealer sheet)">{c => <Select {...c} value={warehouse} onChange={e => { setDefaults({ ...defaults, warehouse_code: e.target.value }); reset(); }}>
              {(lk.data?.warehouses ?? []).map(w => <option key={w.id} value={w.code}>{w.code} · {w.name}</option>)}</Select>}</Field>
            <Field label="Tax code (dealer sheet)" hint="From the VAT rate master; prices before VAT">{c => <Input {...c} required pattern="^[A-Z0-9_]{1,16}$" value={defaults.tax_code}
              onChange={e => { setDefaults({ ...defaults, tax_code: e.target.value.trim().toUpperCase() }); reset(); }} />}</Field>
          </>}
        </div>
        <Field label="CSV file">{c => <Input {...c} type="file" accept=".csv,text/csv" disabled={!p.canWrite}
          onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ name: f.name, content }); setResult(null); }); }} />}</Field>
        <Field label="CSV content">{c => <Textarea {...c} mono rows={6} disabled={!p.canWrite} value={file.content}
          onChange={e => { setFile({ ...file, content: e.target.value }); setResult(null); }} placeholder={history.data?.template} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy || !p.canWrite || !file.content || (kind === 'prices' && !entity)} onClick={() => go('validate_only')}>Validate rows</Button>
          <Button disabled={busy || !clean} icon={<Upload size={16} aria-hidden="true" />} onClick={() => go('commit')}>{k.commit}</Button>
        </div>
      </div>
    </Panel>
    {result && <Panel title="Validation result" flush={problems.length > 0}>
      <Notice tone={result.already_committed ? 'info' : problems.length ? 'warning' : 'success'}
        className={problems.length ? 'mx-4 sm:mx-5' : undefined}>{summary(result)}</Notice>
      {problems.length > 0 && <DataTable caption="Problems" columns={PROBLEMS} rows={problems} rowKey={e => e.key} className="mt-4" />}
    </Panel>}
    <Panel title="Import history" flush>
      <DataTable caption="Committed imports" columns={historyColumns(k.count, tz)} rows={history.data?.items ?? []} rowKey={h => h.id}
        loading={history.loading && !history.data} empty={{ title: 'No imports yet', detail: 'Validated files you import appear here.' }} />
    </Panel>
  </div>;
}
