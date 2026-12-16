import type { ReactNode } from 'react';
import type { DataColumn, DataTableProps } from '../DataTable';

/** Heat tint 0..4 (0 = none) from utils/pnl heatLevel; decoration only, the figure is always printed. */
export type HeatLevel = 0 | 1 | 2 | 3 | 4;
/** `total`: a subtotal / consolidated line; `muted`: a memo line (e.g. an intercompany elimination). */
export type RowTone = 'total' | 'muted';

export interface ReportColumn<T> extends DataColumn<T> {
  /** Tint for this column's cell in a row; null / undefined = none. */
  heat?: (row: T) => HeatLevel | null | undefined;
}

export interface ReportTableProps<T> extends Omit<DataTableProps<T>, 'columns'> {
  columns: ReportColumn<T>[];
  rowTone?: (row: T) => RowTone | undefined;
  /** Full-width detail row under a row (e.g. a region's orders); null for none. */
  detail?: (row: T) => ReactNode;
}
