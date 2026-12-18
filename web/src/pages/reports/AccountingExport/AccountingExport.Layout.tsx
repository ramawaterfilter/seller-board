import { useState } from 'react';
import { Download } from 'lucide-react';
import { api } from '../../../services/http';
import { Button, Input, Text } from '../../../components/atoms';
import { Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { profitPath } from '../../../services/profit';
import { useApiGet } from '../../../hooks/useApiGet';
import { useReportFilter } from '../../../hooks/useReportFilter';
import { downloadFile } from '../../../services/http';
import { useRunner } from '../../../hooks/useRunner';
import type { AccountingExportProps, AccountMap } from './AccountingExport.Types';

/* Journal export and account mapping (SCR-113, WP-25). A file for the accountant; nothing is
   posted to an accounting system. */
export function AccountingExport({ workspace, preview, onSessionExpired, csrf, readOnly }: AccountingExportProps) {
  const { filter } = useReportFilter();
  const accounts = useApiGet<{ items: AccountMap[] }>(preview || !workspace ? null : '/finance/accounts', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, accounts.retry);
  const [edits, setEdits] = useState<Record<string, string>>({});
  if (preview) return <EmptyState title="Preview shows the layout only" detail="Sign in to a workspace to export the journal." />;
  const params = profitPath('accounting-export', filter).replace('/profit/', '/finance/');
  const columns: DataColumn<AccountMap>[] = [
    { key: 'line', header: 'P&L line', rowHeader: true, cell: a => a.pnl_line.replace(/_/g, ' ') },
    { key: 'account', header: 'Account', className: 'min-w-64', cell: a => <Input aria-label={`Account for ${a.pnl_line}`} maxLength={120} disabled={readOnly}
      value={edits[a.pnl_line] ?? a.account} onChange={e => setEdits({ ...edits, [a.pnl_line]: e.target.value })} /> },
  ];
  return <div className="flex flex-col gap-4">
    {readOnly && <Notice tone="warning">Read only: downloads work; saving exports, schedules and finance settings needs the right role outside demo workspaces.</Notice>}
    {(error || accounts.error) && <ErrorState message={error || accounts.error!} />}
    <Panel title="Journal export"
      footer="The settlement bridge (payouts vs their events) appears once Shopify Payments payouts are imported.">
      <div className="flex max-w-3xl flex-col items-start gap-3">
        <Button disabled={busy} icon={<Download size={16} aria-hidden="true" />}
          onClick={() => void run(() => downloadFile(params, workspace, 'journal.csv'))}>Download journal CSV</Button>
        <Text as="p" tone="muted">One balanced entry per month and store: income and costs against a channel clearing account, for the
          period chosen above. A file for your accountant; nothing is posted to an accounting system. QuickBooks and Tally import
          formats will follow once the accountant confirms them. Entries with missing COGS or FX rates are marked unavailable.</Text>
      </div>
    </Panel>
    <Panel title="Account mapping" flush onSubmit={e => { e.preventDefault();
      void run(() => api('/finance/accounts', { method: 'PUT', headers: { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf },
        body: JSON.stringify({ accounts: edits }) })).then(ok => { if (ok) setEdits({}); }); }}
      actions={!readOnly && <Button type="submit" disabled={busy || !Object.keys(edits).length}>Save mapping</Button>}>
      <DataTable caption="P&L line to general-ledger account" columns={columns} rows={accounts.data?.items ?? []} rowKey={a => a.pnl_line}
        loading={accounts.loading && !accounts.data} empty={{ title: 'No P&L lines' }} />
    </Panel>
  </div>;
}
