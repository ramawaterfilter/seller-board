/* Layer: organisms > ReportTable. Purpose: DataTable for reports: subtotal and memo rows, a heat tint
   per cell (P&L and trend heatmaps; the value stays printed, colour is never the only signal) and an
   optional full-width detail row. Same quiet type scale as DataTable. */
import { Fragment } from 'react';
import { cx } from '../../../utils/cx';
import type { HeatLevel, ReportTableProps, RowTone } from './ReportTable.Types';

const ALIGN = { left: 'text-left', right: 'text-right tabular-nums' } as const;
const HEAT: Record<HeatLevel, string> = { 0: '', 1: 'bg-accent/15', 2: 'bg-accent/30', 3: 'bg-accent/45', 4: 'bg-accent/60' };
const TONE: Record<RowTone, string> = { total: 'border-t-line-strong font-medium', muted: 'text-muted' };

export function ReportTable<T>({ caption, columns, rows, rowKey, loading = false, empty, className, rowTone, detail }: ReportTableProps<T>) {
  return <div className={cx('relative min-w-0 overflow-x-auto', className)}>
    <table className="w-full border-collapse text-left">
      <caption className="sr-only">{caption}</caption>
      <thead><tr>{columns.map(c => <th key={c.key} scope="col"
        className={cx('whitespace-nowrap bg-table-head px-4 py-2 text-xs font-medium text-muted', ALIGN[c.align ?? 'left'])}>
        {c.header}</th>)}</tr></thead>
      <tbody>
        {loading && <tr><td colSpan={columns.length} role="status" className="border-t border-line px-4 py-6 text-sm text-muted">
          Loading…</td></tr>}
        {!loading && rows.length === 0 && <tr><td colSpan={columns.length} className="border-t border-line px-4 py-8 text-center">
          <p className="m-0 text-sm font-medium text-text">{empty?.title ?? 'No rows'}</p>
          {empty?.detail && <p className="m-0 mt-1 text-sm text-muted">{empty.detail}</p>}</td></tr>}
        {!loading && rows.map(row => {
          const tone = rowTone?.(row);
          const more = detail?.(row);
          return <Fragment key={rowKey(row)}>
            <tr data-tone={tone} className="transition-colors duration-150 ease-standard hover:bg-surface-alt">
              {columns.map(c => {
                const cls = cx('border-t border-line px-4 py-3 align-top text-sm font-normal text-text', ALIGN[c.align ?? 'left'],
                  tone && TONE[tone], HEAT[c.heat?.(row) ?? 0], c.className);
                return c.rowHeader ? <th key={c.key} scope="row" className={cx(cls, 'whitespace-normal')}>{c.cell(row)}</th>
                  : <td key={c.key} className={cls}>{c.cell(row)}</td>;
              })}</tr>
            {more != null && more !== false && <tr><td colSpan={columns.length} className="border-t border-line bg-surface-alt px-4 py-3">{more}</td></tr>}
          </Fragment>;
        })}
      </tbody>
    </table>
  </div>;
}
