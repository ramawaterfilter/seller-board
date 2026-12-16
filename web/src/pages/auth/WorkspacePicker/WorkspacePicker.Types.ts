import type { ReactNode } from 'react';
import type { Identity } from '../../../services/auth';

export interface WorkspacePickerProps {
  identity: Identity | null;
  /** Session-level error (e.g. sign out failed). */
  error: string;
  /** Theme toggle (owned by the app). */
  theme: ReactNode;
  onPick: (workspaceId: string) => void;
  onLogout: () => void;
  signingOut: boolean;
}
