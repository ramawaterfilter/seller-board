import { api } from './api';
import type { MoneyValue } from './profitApi';

/* Wire types and writes for /api/v1 costing endpoints (replica M5a). Amounts go out as
   decimal strings exactly as typed (validated server-side), never as JS numbers. */
export interface ProductItem {
  product_id: string; variant_id: string; sku: string; title: string; tags: string[]; hidden: boolean;
  cogs_method: string; current_unit_cost: MoneyValue | null; current_since: string | null;
  batches: number; units_sold: number; units_without_cogs: number;
  cogs_status: 'present' | 'partial' | 'missing';
}
export interface Batch {
  id: string; variant_id: string; store_id: string | null; method: string; receipt_date: string;
  unit_cost: MoneyValue; comment: string | null; source: string; revision: number;
}
export interface BatchList { variant: { id: string; sku: string; title: string; cogs_method: string }; items: Batch[] }
export interface FeeCode {
  id: string; channel: string; fee_code: string; pnl_line: string; revision: number;
  events: number; totals: MoneyValue[]; last_posted: string | null; classified_at: string | null;
}
export interface FeeTaxonomy { items: FeeCode[]; pnl_lines: string[]; timezone: string }

export const AMOUNT_PATTERN = '^\\d{1,14}(\\.\\d{1,4})?$';

export function send<T>(method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', path: string, workspace: string,
  csrf: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method, headers: { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export const PNL_LINE_LABELS: Record<string, string> = {
  payment_fee: 'Payment fees', marketplace_fee: 'Marketplace fees', shipping: 'Shipping costs',
  refund_admin: 'Refund admin fees', tax_withheld: 'Tax withheld', other: 'Other fees',
  unclassified: 'Unclassified',
};
