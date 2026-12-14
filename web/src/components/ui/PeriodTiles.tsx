import type { ReactNode } from 'react';
import { Tile } from './Tile';

const PERIODS = [
  { key: 'today', label: 'Today', tone: 'today' as const },
  { key: 'yesterday', label: 'Yesterday', tone: 'yesterday' as const },
  { key: 'mtd', label: 'MTD', tone: 'mtd' as const },
  { key: 'forecast', label: 'This month (forecast)', tone: 'forecast' as const },
  { key: 'lastmonth', label: 'Last month', tone: 'lastmonth' as const },
];

/* Presentational shell: values arrive as ReactNode so money renders through
   <Money> at the call site; no data wiring here (WP-08/WP-32). */
export function PeriodTiles({ values, active, onSelect }: {
  values?: Partial<Record<string, ReactNode>>;
  active?: string;
  onSelect?: (period: string) => void;
}) {
  return <div className="tile-grid">
    {PERIODS.map(period => <Tile key={period.key} label={period.label} tone={period.tone}
      value={values?.[period.key]} active={active === period.key}
      onClick={onSelect ? () => onSelect(period.key) : undefined} />)}
  </div>;
}
