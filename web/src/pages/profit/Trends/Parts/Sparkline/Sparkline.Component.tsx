import Decimal from 'decimal.js';
import { Text } from '../../../../../components/atoms';
import type { TrendValue } from '../../../../../services/profit';
import type { SparklineProps } from './Sparkline.Types';

/** A trend value as a Decimal (money amount or ratio string); null stays null. */
export const amountOf = (v: TrendValue | undefined): Decimal | null =>
  v === null || v === undefined ? null : new Decimal(typeof v === 'object' ? v.amount : v);

/* Monthly trend line for one product (SCR-015); geometry is the only number conversion. Drawn in
   the accent through currentColor; fewer than two known months shows a dash. */
export function Sparkline({ values, label }: SparklineProps) {
  const nums = values.map(amountOf);
  const known = nums.filter((n): n is Decimal => n !== null);
  if (known.length < 2) return <Text size="xs" tone="muted">—</Text>;
  const lo = Decimal.min(...known), hi = Decimal.max(...known);
  const span = hi.minus(lo);
  const pts = nums.map((n, i) => n === null ? null
    : `${(i / (nums.length - 1)) * 96 + 2},${span.isZero() ? 12 : 22 - n.minus(lo).dividedBy(span).times(20).toNumber()}`);
  return <Text tone="accent"><svg width="104" height="24" viewBox="0 0 100 24" role="img" aria-label={`${label} trend`}>
    <polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={pts.filter(Boolean).join(' ')} /></svg></Text>;
}
