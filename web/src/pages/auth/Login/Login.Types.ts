import type { ReactNode } from 'react';

export interface LoginProps {
  onAuthenticated: () => Promise<void>;
  /** Opens the interface preview (no account access). */
  preview: () => void;
  theme: string;
  toggleTheme: () => void;
  /** Message above the page, e.g. a session-restore error with retry. */
  notice?: ReactNode;
}
