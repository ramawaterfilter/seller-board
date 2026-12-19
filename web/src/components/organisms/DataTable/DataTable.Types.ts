import type { ReactNode } from 'react';

export interface DataColumn<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Numbers align right with tabular figures. */
  align?: 'left' | 'right';
  /** Renders this column as the row header (<th scope="row">). */
  rowHeader?: boolean;
  className?: string;
}

export interface DataTableProps<T> {
  /** Accessible table name (visually hidden). */
  caption: string;
  columns: DataColumn<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  loading?: boolean;
  empty?: { title: string; detail?: string };
  className?: string;
  /** Lists longer than 20 rows page in the browser (20 / 50 / 100 per page); false when the screen
      pages itself (server paging or its own pager). */
  paginate?: boolean;
}
