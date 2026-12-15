import Decimal from 'decimal.js';
import { Money } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { FLAG_LABELS, type Flag, type MoneyValue } from '../../profitApi';

/* Presentation only: API strings in, text out. Ratios are formatted with decimal.js
   (no float maths on amounts); null renders an explicit dash, never 0. */

export function MoneyText({ value, className }: { value: MoneyValue | null | undefined; className?: string }) {
  if (!value) return <span className={className} aria-label="unavailable">—</span>;
  return <Money value={value.amount} currency={value.currency} className={className} />;
}

export function percent(ratio: string | null | undefined, places = 1): string {
  if (ratio == null) return '—';
  return `${new Decimal(ratio).times(100).toDecimalPlaces(places, Decimal.ROUND_HALF_EVEN).toFixed(places)}%`;
}

export function multiple(ratio: string | null | undefined): string {
  if (ratio == null) return '—';
  return `${new Decimal(ratio).toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2)}×`;
}

export function signedPercent(ratio: string | null | undefined): string {
  if (ratio == null) return 'Comparison unavailable';
  const text = percent(ratio);
  return new Decimal(ratio).isNegative() ? text : `+${text}`;
}

export function Flags({ flags }: { flags: Flag[] }) {
  if (!flags.length) return null;
  return <span className="flag-row">{flags.map(flag =>
    <StatusBadge key={flag} tone={flag === 'AD_SPEND_ESTIMATE' || flag === 'ESTIMATE' ? 'info' : 'warning'}
      label={FLAG_LABELS[flag] ?? flag} />)}</span>;
}

/** Pick a heat level 0..4 for a value against the row's largest magnitude (tint only). */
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
