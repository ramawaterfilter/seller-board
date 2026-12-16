import Decimal from 'decimal.js';
import type { MoneyValue } from '../../services/profit';

/** Pick a heat level 0..4 for a value against the row's largest magnitude (tint only, never a figure). */
export function heatLevel(value: MoneyValue | null, max: Decimal): 0 | 1 | 2 | 3 | 4 {
  if (!value || max.isZero()) return 0;
  const share = new Decimal(value.amount).abs().dividedBy(max);
  return Math.min(4, Math.ceil(share.times(4).toNumber())) as 0 | 1 | 2 | 3 | 4;
}

export const LINE_LABELS: Record<string, string> = {
  sales: 'Sales', advertising: 'Advertising', shipping_costs: 'Shipping costs', pick_pack: 'Pick & pack', return_costs: 'Return costs',
  payment_fees: 'Payment fees',
  unclassified_fees: 'Unclassified fees', other_fees: 'Other fees', cogs: 'Cost of goods',
  tax: 'Tax (output, net of refunds)', gross_profit: 'Gross profit', net_profit: 'Net profit',
  net_sales: 'Net sales (ex tax)', contribution_before_ads: 'Contribution before ads',
  contribution_after_ads: 'Contribution after ads', expenses: 'Expenses',
  variable_expenses: 'Variable expenses', indirect_expenses: 'Indirect expenses',
};

export const TOTAL_LINES = new Set(['gross_profit', 'net_profit', 'contribution_before_ads',
  'contribution_after_ads']);
