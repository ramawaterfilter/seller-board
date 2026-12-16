import type { ReactNode } from 'react';

export interface ChoiceCardProps {
  icon: ReactNode;
  title: string;
  /** Quiet second line, e.g. an id. */
  detail?: string;
  onClick: () => void;
}
