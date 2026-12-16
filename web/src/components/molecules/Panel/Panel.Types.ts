import type { ReactNode } from 'react';

export interface PanelProps {
  title: string;
  description?: ReactNode;
  /** Buttons or controls on the right of the header. */
  actions?: ReactNode;
  footer?: ReactNode;
  /** `flush` drops body padding (tables run edge to edge). */
  flush?: boolean;
  className?: string;
  children?: ReactNode;
}
