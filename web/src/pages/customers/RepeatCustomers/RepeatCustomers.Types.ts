import type { MoneyValue } from '../../../services/profit';

export interface RepeatCustomersProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
}

export interface Brand { brand: string; buyers: number; repeat_buyers: number; repeat_rate: string | null;
  orders_per_repeat_buyer: string | null; sales: MoneyValue | null; repeat_sales: MoneyValue | null; repeat_share: string | null }
export interface Repeat { currency: string; from: string; to: string; as_of: string; history_from: string | null;
  history_incomplete: boolean; unknown_buyer_orders: number; flags: string[];
  brands: Brand[]; subscriptions: { source: string | null; label: string } }
