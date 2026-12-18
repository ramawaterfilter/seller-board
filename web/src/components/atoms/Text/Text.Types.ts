import type { ReactNode } from 'react';

export type TextTone = 'default' | 'muted' | 'accent' | 'success' | 'warning' | 'danger';
export type TextSize = 'xs' | 'sm' | 'md' | 'lg';

export interface TextProps {
  as?: 'span' | 'p' | 'div';
  tone?: TextTone;
  size?: TextSize;
  weight?: 'normal' | 'medium';
  /** Monospace for codes such as SKUs and ids. */
  mono?: boolean;
  /** Tabular figures for numbers in columns. */
  tabular?: boolean;
  /** Put on its own line (block display). */
  block?: boolean;
  /** Break long unbroken strings (URLs, ids) anywhere so they do not widen their column. */
  breakAll?: boolean;
  className?: string;
  children?: ReactNode;
}
