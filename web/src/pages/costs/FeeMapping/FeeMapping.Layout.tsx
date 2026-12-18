import { useState } from 'react';
import { ApiError } from '../../../services/http';
import { Badge, Button, MoneyText, Select, When } from '../../../components/atoms';
import { Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import { PNL_LINE_LABELS, type FeeCode, type FeeTaxonomy } from '../../../services/costs';
import { send } from '../../../services/http';
import { useApiGet } from '../../../hooks/useApiGet';
import { channelLabel } from '../../../utils/channel';
import type { FeeMappingProps } from './FeeMapping.Types';

/* Fee mapping (SCR-032, CALC-003, GV-011): every observed fee code with its P&L line.
   Unknown codes arrive as Unclassified and are always counted in totals; classifying one
   moves it to a line without changing net profit. */

export function FeeMapping({ workspace, csrf, preview, readOnly, onSessionExpired }: FeeMappingProps) {
  const data = useApiGet<FeeTaxonomy>(preview || !workspace ? null : '/fee-taxonomy', workspace, onSessionExpired);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  // ponytail: not useRunner, because busy is per row
  async function save(row: FeeCode) {
    setBusy(row.id); setError('');
    try {
      await send('PATCH', `/fee-taxonomy/${row.id}`, workspace, csrf,
        { revision: row.revision, pnl_line: choice[row.id] ?? row.pnl_line });
      data.retry();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'The mapping could not be saved.');
    } finally { setBusy(''); }
  }

  if (preview) return <Panel title="Fee codes"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to map fee codes" /></Panel>;

  const unclassified = data.data?.items.filter(r => r.pnl_line === 'unclassified').length ?? 0;
  const columns: DataColumn<FeeCode>[] = [
    { key: 'code', header: 'Fee code', rowHeader: true, cell: row => <>
      <code>{row.fee_code}</code>
      {row.pnl_line === 'unclassified' && <span className="block"><Badge tone="warning" label="Unclassified" /></span>}</> },
    { key: 'channel', header: 'Channel', cell: row => channelLabel(row.channel) },
    { key: 'events', header: 'Events', align: 'right', cell: row => row.events },
    { key: 'total', header: 'Total', align: 'right', cell: row => row.totals.length
      ? row.totals.map(t => <span key={t.currency} className="block"><MoneyText value={t} /></span>) : '—' },
    { key: 'posted', header: 'Last posted', cell: row => row.last_posted
      ? <When value={row.last_posted} tz={data.data?.timezone ?? 'UTC'} /> : '—' },
    { key: 'line', header: 'P&L line', cell: row =>
      <Select aria-label={`P&L line for ${row.fee_code}`} disabled={readOnly} value={choice[row.id] ?? row.pnl_line}
        onChange={e => setChoice({ ...choice, [row.id]: e.target.value })}>
        {(data.data?.pnl_lines ?? []).map(line => <option key={line} value={line}>{PNL_LINE_LABELS[line] ?? line}</option>)}
      </Select> },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: row => !readOnly &&
      <Button variant="secondary" disabled={busy === row.id || (choice[row.id] ?? row.pnl_line) === row.pnl_line}
        onClick={() => void save(row)}>Save<span className="sr-only"> {row.fee_code}</span></Button> },
  ];

  return <Panel title="Fee codes" flush
    actions={data.data && <Badge tone={unclassified ? 'warning' : 'success'}
      label={unclassified ? `${unclassified} unclassified (still counted in totals)` : 'All fee codes classified'} />}
    footer="Reclassifying moves amounts between P&L lines; totals and net profit stay the same">
    {(error || data.error) && <div className="px-4 pb-4"><ErrorState message={error || data.error!} retry={data.error ? data.retry : undefined} /></div>}
    <DataTable caption="Fee codes and their P&L lines" columns={columns} rows={data.data?.items ?? []} rowKey={r => r.id}
      loading={data.loading && !data.data}
      empty={{ title: 'No fee codes yet', detail: 'Fee codes are registered automatically as fee events arrive' }} />
  </Panel>;
}
