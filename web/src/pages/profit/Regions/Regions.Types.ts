import type { MoneyValue, RegionRow } from '../../../services/profit';

export interface RegionsProps { workspace: string; preview: boolean; onSessionExpired: () => void }
export type MapMetric = 'sales' | 'net_profit';

/** One line of the regional totals table: a region, the account-level remainder or the total. */
export interface TotalsLine {
  key: string; kind: 'region' | 'unallocated' | 'total'; region?: RegionRow;
  orders: number | null; units: number | null; sales: MoneyValue | null; net_profit: MoneyValue | null;
}
