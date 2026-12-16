import Decimal from 'decimal.js';

/* Presentation only: API ratio strings in, text out, via decimal.js (no float maths);
   null renders an explicit dash, never 0. */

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
