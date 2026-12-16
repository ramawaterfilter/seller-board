import type { MoneyValue } from '../../../services/profit';

export interface LtvOverviewProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
}

export interface Kpis { customers: number; new_customers: number; sales_per_customer: MoneyValue | null;
  units_per_customer: string | null; orders_per_customer: string | null; profit_per_customer: MoneyValue | null;
  repurchase_rate: string | null; avg_days_between_orders: string | null; cac: MoneyValue | null; roas: string | null;
  poas: string | null }
export interface Buyer { buyer: string; market: string; store: string; channel: string; orders: number; units: number;
  sales: MoneyValue | null; profit: MoneyValue | null; first_purchase: string; last_purchase: string; label: string }
export interface WindowValue { buyers: number; sales_per_buyer: MoneyValue | null; units_per_buyer: string | null;
  orders_per_buyer: string | null; profit_per_buyer: MoneyValue | null; incomplete_history: boolean }
export interface ProductWindows { key: string; label: string | null; sku: string | null; windows: Record<string, WindowValue> }
export interface Ltv { currency: string; from: string; to: string; as_of: string; history_from: string | null;
  history_incomplete: boolean; unknown_buyer_orders: number; flags: string[];
  kpis: Kpis; buyers: Buyer[]; buyer_total: number; product_windows: string[]; products: ProductWindows[] }
