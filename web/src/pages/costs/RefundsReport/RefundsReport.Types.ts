import type { MoneyValue } from '../../../services/profit';

export interface RefundsReportProps { workspace: string; csrf: string; preview: boolean; readOnly: boolean; onSessionExpired: () => void }

/** `order` is the channel id (lineage, e.g. a Shopify gid); `order_ref` the human reference shown
    (order name, else '#' + the gid's number; the API derives it). */
export interface RefundItem { id: string; day: string; store: string; order: string | null; order_ref: string | null; sku: string | null; qty: number; condition: string;
  reason: string | null; principal: MoneyValue; shipping: MoneyValue; tax: MoneyValue; unit_cost: MoneyValue | null;
  cogs_restored: MoneyValue | null; unsellable_loss: MoneyValue | null }

export interface RefundsData {
  items: RefundItem[];
  units: { returned: number; sold: number; sellable: number; pct_refunds: string | null; sellable_pct: string | null };
  totals: { currency: string; refunded: MoneyValue; cogs_restored: MoneyValue | null; unsellable_loss: MoneyValue | null }[];
}

export interface StoreSetting { id: string; name: string; channel: string; refund_booking: string; refunded_cogs_policy: string; revision: number }
