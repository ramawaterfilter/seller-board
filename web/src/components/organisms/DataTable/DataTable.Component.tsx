/* Layer: organisms > DataTable. Purpose: a readable data table: quiet 12 px headers, 14 px cells,
   hairline rows, right-aligned tabular numbers, explicit loading and empty rows. Scrolls inside its
   container on narrow screens instead of squeezing columns. */
import { cx } from '../../../utils/cx';
import type { DataTableProps } from './DataTable.Types';

const ALIGN = { left: 'text-left', right: 'text-right tabular-nums' } as const;

export function DataTable<T>({ caption, columns, rows, rowKey, loading = false, empty, className }: DataTableProps<T>) {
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
        {!loading && rows.map(row => <tr key={rowKey(row)} className="transition-colors duration-150 ease-standard hover:bg-surface-alt">
          {columns.map(c => {
            const cls = cx('border-t border-line px-4 py-3 align-top text-sm font-normal text-text', ALIGN[c.align ?? 'left'], c.className);
            // min-w-48: the name column keeps a readable width; the table scrolls instead of squeezing it
            return c.rowHeader ? <th key={c.key} scope="row" className={cx(cls, 'min-w-48 whitespace-normal bg-transparent')}>{c.cell(row)}</th>
              : <td key={c.key} className={cls}>{c.cell(row)}</td>;
          })}</tr>)}
      </tbody>
    </table>
  </div>;
}
