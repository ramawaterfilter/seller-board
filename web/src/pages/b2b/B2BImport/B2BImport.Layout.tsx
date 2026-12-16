import { useState } from 'react';
import { Upload } from 'lucide-react';
import { Button, Input, Textarea } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { When } from '../../../components/ui/When';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import type { B2BImportProps, ImportedFile, ImportResult } from './B2BImport.Types';

/* B2B import (SCR-126; REQ-109): validate_only writes nothing; commit is enabled only for content
   that validated cleanly, and only ever creates drafts (approval and posting stay with a checker). */
interface Problem { key: string; where: string; field: string; message: string }
const PROBLEMS: DataColumn<Problem>[] = [
  { key: 'where', header: 'Row / invoice', rowHeader: true, cell: e => e.where },
  { key: 'field', header: 'Field', cell: e => e.field },
  { key: 'message', header: 'Problem', cell: e => e.message },
];
const HISTORY: DataColumn<ImportedFile>[] = [
  { key: 'file', header: 'File', rowHeader: true, cell: h => h.file_name },
  { key: 'rows', header: 'Rows', align: 'right', cell: h => h.row_count },
  { key: 'drafts', header: 'Drafts', align: 'right', cell: h => h.documents },
  { key: 'imported', header: 'Imported', cell: h => <When value={h.created_at} tz="Asia/Kolkata" /> },
];

function summary(r: ImportResult) {
  if (r.already_committed) return 'Already imported earlier';
  return `${r.rows} rows · ${r.documents} invoices · ${r.errors.length} errors · ${r.duplicates.length} duplicates`;
}

export function B2BImport(p: B2BImportProps) {
  const history = useApiGet<{ items: ImportedFile[]; template: string }>(
    p.preview || !p.workspace ? null : '/b2b/import', p.workspace, p.onSessionExpired);
  const { busy, error, run } = useRunner(p.onSessionExpired, history.retry);
  const [file, setFile] = useState({ name: 'invoices.csv', content: '' });
  const [result, setResult] = useState<ImportResult | null>(null);
  const [validated, setValidated] = useState('');
  if (p.preview) return <Panel title="B2B"><EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to work with B2B documents" /></Panel>;

  const go = (mode: 'validate_only' | 'commit') => void run(async () => {
    const r = await send<ImportResult>('POST', '/b2b/import', p.workspace, p.csrf, { mode, file_name: file.name, content: file.content });
    setResult(r);
    setValidated(mode === 'validate_only' && !r.errors.length && !r.duplicates.length ? file.content : '');
  });
  const clean = validated !== '' && validated === file.content;
  const problems: Problem[] = result ? [
    ...result.errors.map((e, i) => ({ key: `e${i}`, where: `Row ${e.row}`, field: e.field, message: e.message })),
    ...result.duplicates.map((d, i) => ({ key: `d${i}`, where: d.invoice_key, field: 'external_ref',
      message: `${d.external_ref} already exists as a ${d.source.replace(/_/g, ' ')}; a sale is never counted twice` })),
  ] : [];

  return <div className="flex flex-col gap-4">
    {error && <ErrorState message={error} />}
    <Panel title="Import invoice drafts (CSV)"
      footer="Validation checks every row and writes nothing. Creating drafts repeats the same checks and only makes drafts; each still needs approval and posting by a checker. The same file is never imported twice. Cells starting with = + or @ are refused.">
      <div className="flex max-w-3xl flex-col gap-4">
        <Field label="CSV file">{c => <Input {...c} type="file" accept=".csv,text/csv" disabled={!p.canWrite}
          onChange={e => { const f = e.target.files?.[0]; if (f) void f.text().then(content => { setFile({ name: f.name, content }); setResult(null); }); }} />}</Field>
        <Field label="CSV content">{c => <Textarea {...c} mono rows={6} disabled={!p.canWrite} value={file.content}
          onChange={e => { setFile({ ...file, content: e.target.value }); setResult(null); }} placeholder={history.data?.template} />}</Field>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={busy || !p.canWrite || !file.content} onClick={() => go('validate_only')}>Validate rows</Button>
          <Button disabled={busy || !clean} icon={<Upload size={16} aria-hidden="true" />} onClick={() => go('commit')}>Create drafts</Button>
        </div>
      </div>
    </Panel>
    {result && <Panel title="Validation result" flush={problems.length > 0}>
      <Notice tone={result.already_committed ? 'info' : problems.length ? 'warning' : 'success'}
        className={problems.length ? 'mx-4 sm:mx-5' : undefined}>{summary(result)}</Notice>
      {problems.length > 0 && <DataTable caption="Problems" columns={PROBLEMS} rows={problems} rowKey={e => e.key} className="mt-4" />}
    </Panel>}
    <Panel title="Import history" flush>
      <DataTable caption="Committed imports" columns={HISTORY} rows={history.data?.items ?? []} rowKey={h => h.id}
        loading={history.loading && !history.data} empty={{ title: 'No imports yet', detail: 'Validated files you import appear here.' }} />
    </Panel>
  </div>;
}
