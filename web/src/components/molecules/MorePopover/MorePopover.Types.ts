import type { ReactNode } from 'react';

export interface MorePopoverProps {
  /** Button text and the popover's accessible name, e.g. "More · P&L". */
  label?: string;
  children: ReactNode;
}
