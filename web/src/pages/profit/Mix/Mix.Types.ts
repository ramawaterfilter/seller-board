import type { MoneyValue } from '../../../services/profit';

export interface MixProps {
  workspace: string; preview: boolean; onSessionExpired: () => void;
  onOpenCell: (entity: string, channel: string) => void; onOpenInvoice: (invoiceId: string) => void;
}
export type FxMode = 'ledger' | 'period_end';
export type SalesBasis = 'compat' | 'cm';
export type MixPane = 'matrix' | 'side';

export interface Pair { entity: MoneyValue | null; reporting: MoneyValue | null }
export interface MixRow {
  kind: 'entity' | 'elimination' | 'consolidated'; entity_id: string | null; entity_name: string;
  entity_currency: string | null; cells: Record<string, Pair | undefined>; shares: Record<string, string | null>;
}
export interface FxRate { id: number | string; base: string; quote: string; rate: string; date: string; source: string }
export interface Mix {
  currency: string; from: string; to: string; basis: SalesBasis; fx: FxMode;
  channels: string[]; rows: MixRow[];
  fx_rates: FxRate[];
  eliminations: { invoice_id: string; invoice_ref: string; day: string; seller_entity: string; buyer_entity: string; amount: MoneyValue | null }[];
  unrealised: { status: 'unknown' | 'computed'; ic_sales: MoneyValue | null; ic_cost: MoneyValue | null;
    unsold_share: string | null; amount: MoneyValue | null; detail: string };
  unmatched: { invoice_id: string; invoice_ref: string; seller_entity: string; buyer_entity: string; amount: MoneyValue | null }[];
  flags: string[]; status: 'complete' | 'incomplete';
}
