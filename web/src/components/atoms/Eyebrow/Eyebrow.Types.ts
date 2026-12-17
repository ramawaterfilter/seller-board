export interface EyebrowProps {
  /** accent: above an auth heading (weight 500); muted: a navigation group caption. */
  tone?: 'accent' | 'muted';
  className?: string;
  children: string;
}
