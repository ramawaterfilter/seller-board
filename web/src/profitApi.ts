import { useCallback, useEffect, useState } from 'react';
import { api, ApiError } from './api';
import { DEFAULT_FILTER, type ReportFilter } from './shell/filters';

/* Wire types of /api/v1/profit/* (replica M3). Money is {amount: 4-dp string, currency};
   ratios are 4-dp strings; null means unknown (flags say why) — never coerce to 0. */
export interface MoneyValue { amount: string; currency: string }
export type Flag = 'COGS_MISSING' | 'FX_MISSING' | 'AD_SPEND_ESTIMATE' | 'UNCLASSIFIED_FEE'
  | 'PL_MODE_MISMATCH' | 'ESTIMATE' | string;

export interface Metrics {
  sales: MoneyValue | null; net_sales: MoneyValue | null; ad_cost: MoneyValue | null; expenses: MoneyValue | null;
  cogs: MoneyValue | null; gross_profit: MoneyValue | null; net_profit: MoneyValue | null;
  np_margin: string | null; gp_margin: string | null; roi: string | null; roas: string | null;
  poas: string | null; mer: string | null; tacos: string | null; aov: string | null;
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
  key: string; country: string | null; region: string | null; detail: 'region' | 'country' | 'unknown';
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
export function profitPath(endpoint: string, filter: ReportFilter, extra: Record<string, string> = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filter) as [keyof ReportFilter, string][]) {
    if (value !== DEFAULT_FILTER[key] || key === 'period') query.set(key, value);
  }
  for (const [key, value] of Object.entries(extra)) query.set(key, value);
  return `/profit/${endpoint}?${query.toString()}`;
}

export interface Loaded<T> { data?: T; error?: string; loading: boolean; retry: () => void }

/** GET with abort on change; 401 hands control back to the session owner. */
export function useApiGet<T>(path: string | null, workspace: string, onSessionExpired: () => void): Loaded<T> {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: !!path });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt(n => n + 1), []);
  useEffect(() => {
    if (!path) { setState({ loading: false }); return; }
    const controller = new AbortController();
    setState(current => ({ data: current.data, loading: true }));
    api<T>(path, { headers: { 'X-Workspace-Id': workspace }, signal: controller.signal })
      .then(data => setState({ data, loading: false }))
      .catch(error => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) onSessionExpired();
        else setState({ loading: false, error: error instanceof Error ? error.message : 'Unable to load.' });
      });
    return () => controller.abort();
  }, [path, workspace, onSessionExpired, attempt]);
  return { ...state, retry };
}

export const FLAG_LABELS: Record<string, string> = {
  COGS_MISSING: 'COGS missing', FX_MISSING: 'FX rate missing', AD_SPEND_ESTIMATE: 'Ad spend est.',
  UNCLASSIFIED_FEE: 'Unclassified fees', PL_MODE_MISMATCH: 'P&L mode mismatch', ESTIMATE: 'Estimate',
  SHIPPING_COST_MISSING: 'Shipping profile missing', PICK_PACK_MISSING: 'Pick & pack profile missing',
  RETURN_COST_MISSING: 'Return cost profile missing',
  COURIER_UNMATCHED: 'Courier charges unmatched', COURIER_INVOICE_UNBALANCED: 'Courier invoice held',
  COURIER_PARTIAL: 'Some orders without courier charges',
  FULFILMENT_ESTIMATE: 'Fulfilment est.', PAYMENT_FEE_ESTIMATE: 'Payment fee est.', PAYMENT_FEE_PENDING: 'Payment fee pending',
};
