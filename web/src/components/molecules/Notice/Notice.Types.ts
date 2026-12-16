import type { ReactNode } from 'react';

export type NoticeTone = 'info' | 'warning' | 'danger' | 'success';

export interface NoticeProps {
  tone?: NoticeTone;
  children: ReactNode;
  /** Extra action on the right, e.g. a retry button. */
  action?: ReactNode;
  className?: string;
}
