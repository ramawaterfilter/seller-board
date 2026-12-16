import { useState, type FormEvent } from 'react';
import { Download } from 'lucide-react';
import { Button, Select, Text } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { When } from '../../../components/ui/When';
import { send } from '../../../services/http';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { downloadFile } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import type { ExportRow, ReportsCatalogueProps } from './ReportsCatalogue.Types';

/* Reports catalogue and exports (SCR-110, WP-11 / WP-25). Files are built by the API from the same
   engines as the screens; this page only downloads them. */
const FORMATS: [string, string][] = [['xlsx', 'Excel (XLSX)'], ['csv', 'CSV'], ['json', 'JSON'], ['bundle', 'Claude-ready bundle (ZIP)']];

export function ReportsCatalogue({ workspace, preview, onSessionExpired, csrf, readOnly }: ReportsCatalogueProps) {
  const { filter } = useReportFilter();
  const catalogue = useApiGet<{ items: { code: string; title: string }[] }>(preview || !workspace ? null : '/reports', workspace, onSessionExpired);
  const history = useApiGet<{ items: ExportRow[] }>(preview || !workspace ? null : '/exports', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, history.retry);
  const [code, setCode] = useState('dashboard_by_month');
  const [format, setFormat] = useState('xlsx');
  if (preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to export reports." />;
  const params = new URLSearchParams(profitPath('x', filter).split('?')[1]);
  function exportNow(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      if (readOnly) {  // demo / read-only: stream without keeping a copy
        await downloadFile(`/reports/${code}/export?${params}&format=${format}`, workspace, `${code}.${format}`);
        return;
      }
      const made = await send<{ export_id: string; file_name: string }>('POST', `/reports/${code}/run`, workspace, csrf,
        { format, params: Object.fromEntries(params) });
      await downloadFile(`/exports/${made.export_id}`, workspace, made.file_name);
    });
  }
  const title = (c: string) => catalogue.data?.items.find(i => i.code === c)?.title ?? c;
  const columns: DataColumn<ExportRow>[] = [
    { key: 'report', header: 'Report', rowHeader: true, cell: x => <>{title(x.report_code)}<Text block tone="muted" size="xs">{x.file_name}{x.schedule_id ? ' · scheduled' : ''}</Text></> },
    { key: 'format', header: 'Format', cell: x => x.format.toUpperCase() },
    { key: 'rows', header: 'Rows', align: 'right', cell: x => x.rows },
    { key: 'created', header: 'Created', cell: x => <When value={x.created_at} tz="UTC" /> },
    { key: 'download', header: <span className="sr-only">Download</span>, cell: x => <Button variant="secondary" aria-label={`Download ${x.file_name}`}
      disabled={busy} onClick={() => void run(() => downloadFile(`/exports/${x.id}`, workspace, x.file_name))}>Download</Button> },
  ];
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: downloads work; saving exports, schedules and finance settings needs the right role outside demo workspaces.</Notice>}
    {(error || catalogue.error) && <ErrorState message={error || catalogue.error!} />}
    <Panel title="Export a report" onSubmit={exportNow}
      footer="Uses the period, entity, channel, store and currency chosen above. The Claude-ready bundle adds a schema and data dictionary so an assistant can read the file without guessing. Empty cells mean unknown, never zero.">
      <div className="grid items-end gap-4 sm:grid-cols-4">
        <Field label="Report" className="sm:col-span-2">{f => <Select {...f} value={code} onChange={e => setCode(e.target.value)}>
          {(catalogue.data?.items ?? []).map(r => <option key={r.code} value={r.code}>{r.title}</option>)}</Select>}</Field>
        <Field label="Format">{f => <Select {...f} value={format} onChange={e => setFormat(e.target.value)}>
          {FORMATS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        <div><Button type="submit" disabled={busy} icon={<Download size={16} aria-hidden="true" />}>Export</Button></div>
      </div>
    </Panel>
    <Panel title="Recent exports · kept 30 days" flush>
      <DataTable caption="Recent exports" columns={columns} rows={history.data?.items ?? []} rowKey={x => x.id} loading={history.loading && !history.data}
        empty={{ title: 'No saved exports', detail: 'Exports you run are kept here for 30 days.' }} />
    </Panel>
  </div>;
}
