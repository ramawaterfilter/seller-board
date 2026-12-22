/* Wire types of /api/v1/profit/* (replica M3). Money is {amount: 4-dp string, currency};
   ratios are 4-dp strings; null means unknown (flags say why) — never coerce to 0. */

export interface MoneyValue { amount: string; currency: string }
export type Flag = 'COGS_MISSING' | 'FX_MISSING' | 'AD_SPEND_ESTIMATE' | 'UNCLASSIFIED_FEE'
  | 'PL_MODE_MISMATCH' | 'ESTIMATE' | string;

export interface Metrics {
  sales: MoneyValue | null; net_sales: MoneyValue | null; ad_cost: MoneyValue | null; expenses: MoneyValue | null;
  cogs: MoneyValue | null; gross_profit: MoneyValue | null; net_profit: MoneyValue | null;
  np_margin: string | null; gp_margin: string | null; roi: string | null; roas: string | null;
  poas: string | null; mer: string | null; tacos: string | null; aov: string | null; asp: string | null;
  pct_refunds: string | null; orders: number; units: number; returned_units: number;
  flags: Flag[]; status: 'fresh' | 'incomplete';
}
interface Envelope {
  currency: string; from: string; to: string; data_as_of: string | null; fx_rate_ids: number[];
  stores: { id: string; name: string; market: string; currency: string }[];
}
export interface Summary extends Envelope { metrics: Metrics }
export interface Tile {
  key: 'today' | 'yesterday' | 'mtd' | 'forecast' | 'last_month'; from: string; to: string;
  prior: { from: string; to: string } | null; metrics: Metrics;
  sales_vs_prior?: { delta: MoneyValue | null; pct: string | null };
}
export interface Tiles extends Envelope { today: string; tiles: Tile[] }
export interface PnlRow {
  line: string; values: (MoneyValue | null)[]; total: MoneyValue | null;
  compare?: MoneyValue | null; delta?: MoneyValue | null; delta_pct?: string | null;
}
export interface CompareWindow { mode: 'previous' | 'yoy'; from: string; to: string }
export interface Pnl extends Envelope {
  grain: 'day' | 'month'; basis: 'compat' | 'cm'; columns: string[]; rows: PnlRow[]; metrics: Metrics;
  compare: CompareWindow | null;
}
export interface RegionRow {
  key: string; country: string | null; region: string | null; detail: 'region' | 'country' | 'unknown' | 'export';
  orders: number; metrics: Metrics;
}
export interface Regions extends Envelope { items: RegionRow[]; unallocated: Metrics | null; totals: Metrics }
export interface OrderItem {
  order_id: string; order_ref: string | null; placed_at: string | null; timezone: string | null; store: string | null;
  channel: string | null; sales_channel: string | null; payment_method: string | null; region: string | null;
  products: string[]; skus: string[]; status: string | null; refund_state: 'none' | 'partial' | 'full'; metrics: Metrics;
}
export interface OrderItems extends Envelope {
  total: number; offset: number; limit: number; items: OrderItem[]; unallocated: Metrics | null; totals: Metrics;
}
export type TrendValue = MoneyValue | string | number | null;
export interface TrendRow {
  key: string; label: string; sku: string | null; values: TrendValue[]; total: TrendValue; forecast: TrendValue;
  compare?: TrendValue; delta?: TrendValue; delta_pct?: string | null;
}
export interface Trends extends Envelope {
  metric: string; months: string[]; forecast_month: string | null; compare: CompareWindow | null; rows: TrendRow[];
}
export interface ProductRow { key: string; label: string; sku: string | null; orders: number; metrics: Metrics }
export interface Products extends Envelope { group_by: string; items: ProductRow[] }

/** Query string for the shared report filter (defaults omitted) plus endpoint extras. */
