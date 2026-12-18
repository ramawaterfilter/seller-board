import type { ReactNode } from 'react';

export interface DialogProps {
  open: boolean;
  /** Heading text; also the dialog's accessible name and part of the close button's name. */
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** Wider body for tables (64 rem). */
  wide?: boolean;
}
