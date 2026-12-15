import { useState } from 'react';
import { ApiError } from '../../api';
import { EmptyState, ErrorState, When } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { PNL_LINE_LABELS, send, type FeeCode, type FeeTaxonomy } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { MoneyText } from '../profit/format';

/* Fee mapping (SCR-032, CALC-003, GV-011): every observed fee code with its P&L line.
   Unknown codes arrive as Unclassified and are always counted in totals; classifying one
   moves it to a line without changing net profit. */
export function FeeMapping({ workspace, csrf, preview, readOnly, onSessionExpired }: {
  workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void;
}) {
  const data = useApiGet<FeeTaxonomy>(preview || !workspace ? null : '/fee-taxonomy', workspace, onSessionExpired);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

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

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to map fee codes." /></section>;
  const unclassified = data.data?.items.filter(r => r.pnl_line === 'unclassified').length ?? 0;
  return <section className="panel data-table" aria-label="Fee mapping">
    <div className="table-toolbar"><h2 className="panel-title">Fee codes</h2>
      {data.data && <StatusBadge tone={unclassified ? 'warning' : 'success'}
        label={unclassified ? `${unclassified} unclassified (still counted in totals)` : 'All fee codes classified'} />}</div>
    {(error || data.error) && <ErrorState message={error || data.error!} retry={data.retry} />}
    <div className="table-scroll"><table>
      <caption className="sr-only">Fee codes and their P&amp;L lines</caption>
      <thead><tr><th scope="col">Fee code</th><th scope="col">Channel</th><th scope="col" className="numeric">Events</th>
        <th scope="col" className="numeric">Total</th><th scope="col">Last posted</th><th scope="col">P&amp;L line</th>
        <th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
      <tbody>{(data.data?.items ?? []).map(row => <tr key={row.id}>
        <th scope="row"><code>{row.fee_code}</code>{row.pnl_line === 'unclassified'
          && <span className="block"><StatusBadge tone="warning" label="Unclassified" /></span>}</th>
        <td>{row.channel}</td><td className="numeric">{row.events}</td>
        <td className="numeric">{row.totals.length ? row.totals.map(t => <span key={t.currency} className="block">
          <MoneyText value={t} /></span>) : '—'}</td>
        <td className="tiny">{row.last_posted ? <When value={row.last_posted} tz={data.data?.timezone ?? 'UTC'} /> : '—'}</td>
        <td><label className="sr-only" htmlFor={`line-${row.id}`}>P&amp;L line for {row.fee_code}</label>
          <select id={`line-${row.id}`} disabled={readOnly} value={choice[row.id] ?? row.pnl_line}
            onChange={e => setChoice({ ...choice, [row.id]: e.target.value })}>
            {(data.data?.pnl_lines ?? []).map(line => <option key={line} value={line}>{PNL_LINE_LABELS[line] ?? line}</option>)}
          </select></td>
        <td>{!readOnly && <button type="button" className="secondary-button"
          disabled={busy === row.id || (choice[row.id] ?? row.pnl_line) === row.pnl_line}
          onClick={() => void save(row)}>Save<span className="sr-only"> {row.fee_code}</span></button>}</td></tr>)}
        {!data.loading && !data.data?.items.length && <tr><td colSpan={7}><EmptyState title="No fee codes yet"
          detail="Fee codes are registered automatically as fee events arrive." /></td></tr>}
      </tbody></table></div>
    <div className="table-footer"><span>Reclassifying moves amounts between P&amp;L lines; totals and net profit stay the same.</span></div>
  </section>;
}
