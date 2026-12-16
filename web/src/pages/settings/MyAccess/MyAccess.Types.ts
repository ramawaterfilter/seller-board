import type { Grant, Identity } from '../../../services/auth';

export interface MyAccessProps {
  identity: Identity | null; workspace: string; grants: Grant[]; preview: boolean;
  canManageUsers: boolean; onNavigate: (path: string) => void;
}
