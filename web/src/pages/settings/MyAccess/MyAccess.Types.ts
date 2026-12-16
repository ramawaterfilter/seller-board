import type { Grant, Identity } from '../../../api';

export interface MyAccessProps {
  identity: Identity | null; workspace: string; grants: Grant[]; preview: boolean;
  canManageUsers: boolean; onNavigate: (path: string) => void;
}
