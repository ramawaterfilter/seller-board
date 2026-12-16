import type { Pnl, Summary } from '../../../services/profit';

export interface SummaryDashboardProps {
  workspace: string; preview: boolean; onSessionExpired: () => void; onOpenStore: (storeId: string) => void;
}
export interface Store {
  id: string; name: string; channel: string; market: string; currency: string;
  active: boolean; legal_entity_id: string | null;
}
/** One account: its P&L in the reporting currency and, when it differs, its own-currency summary. */
export interface Account { store: Store; pnl: Pnl; source: Summary | null }
export interface Loaded { accounts: Account[]; total: Pnl }
export type MoneyKey = 'sales' | 'ad_cost' | 'gross_profit' | 'net_profit';
