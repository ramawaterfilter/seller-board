import type { ReactNode } from 'react';

export interface EmptyStateProps {
  title: string;
  detail?: ReactNode;
  /** The next action, e.g. a Button. */
  action?: ReactNode;
}
