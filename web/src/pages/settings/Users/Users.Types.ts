import type { Grant } from '../../../services/auth';

export interface UsersProps {
  workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void;
}
export interface DirectoryUser {
  id: string; email: string; display_name: string; status: 'active' | 'disabled' | 'invited';
  mfa_email_enabled: boolean; last_login: string | null; role: string | null; grants: Grant[];
}
export interface Invitation {
  id: string; email: string; role: string; grants: Grant[]; status: string;
  created_at: string; expires_at: string; accepted_at: string | null;
}
export interface CreatedInvitation { accept_token: string; email: string; expires_at: string }
