import type { ReactNode } from 'react';

export interface StatCardProps {
  label: string;
  /** The figure: text, <Money>, or a formatted ratio. Unknown renders as "—" upstream. */
  value: ReactNode;
  /** One quiet line: the change with its reference, or what the figure counts. */
  detail?: ReactNode;
  /** Small icon actions in the top-right corner (explain, lineage). */
  actions?: ReactNode;
}
