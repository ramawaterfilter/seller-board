/* Layer: atoms > Money. Purpose: render a 4-dp wire amount; HALF_EVEN to 2 dp via decimal.js
   (never JS floats), tabular figures, INR lakh/crore grouping. Unknown renders "—". */
import Decimal from 'decimal.js';
import { cx } from '../../../utils/cx';
import type { MoneyProps, MoneyTextProps } from './Money.Types';

const SYMBOLS: Record<string, string> = { INR: '₹', GBP: '£', EUR: '€', USD: '$' };

export function formatMoney(value: string, currency: string): string | null {
  let fixed: string;
  try {
    fixed = new Decimal(value).toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2);
  } catch {
    return null;
  }
  const [whole, frac] = fixed.split('.');
  const negative = whole.startsWith('-');
  const digits = negative ? whole.slice(1) : whole;
  // INR uses Indian lakh/crore grouping (12,34,567.89) as in the replica mockup; others 3-digit.
  const grouped = currency === 'INR' && digits.length > 3
    ? `${digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',')},${digits.slice(-3)}`
    : digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const symbol = SYMBOLS[currency] ?? `${currency} `;
  return `${negative ? '-' : ''}${symbol}${grouped}.${frac}`;
}

export function Money({ value, currency, className }: MoneyProps) {
  const text = formatMoney(value, currency);
  if (text === null) {
    return <span className={className} aria-label="amount unavailable">{currency} —</span>;
  }
  return <span className={cx('tabular-nums', className)} data-currency={currency}>{text}</span>;
}

export function MoneyText({ value, className }: MoneyTextProps) {
  if (!value) return <span className={className} aria-label="unavailable">—</span>;
  return <Money value={value.amount} currency={value.currency} className={className} />;
}
