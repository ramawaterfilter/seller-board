import type { ReactNode } from 'react';
import type { WorkspaceDirectory } from '../../../hooks/useWorkspaceDirectory';

export interface TopBarProps {
  directory: WorkspaceDirectory;
  workspaceName: string;
  preview: boolean;
  /** Theme toggle (owned by the app). */
  theme: ReactNode;
  onSearch: () => void;
  onSwitchWorkspace: () => void;
  onMyAccess: () => void;
  onLogout: () => void;
  signingOut: boolean;
  /** mailto: link for the Feedback button; absent when VITE_FEEDBACK_EMAIL is not set. */
  feedbackHref?: string;
}
