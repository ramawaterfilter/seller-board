export interface MoneyProps {
  /** 4-dp wire string, e.g. "1234.5000"; never a number. */
  value: string;
  currency: string;
  className?: string;
}

export interface MoneyValueLike { amount: string; currency: string }

export interface MoneyTextProps {
  /** A wire money value, or null / undefined for unknown (renders a dash, never 0). */
  value: MoneyValueLike | null | undefined;
  className?: string;
}
