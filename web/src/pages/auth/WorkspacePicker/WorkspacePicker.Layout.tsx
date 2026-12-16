import { Building2, LogOut } from 'lucide-react';
import { Button, Text } from '../../../components/atoms';
import { ChoiceCard } from '../../../components/molecules';
import { AuthLayout, EmptyState, ErrorState } from '../../../components/templates';
import type { WorkspacePickerProps } from './WorkspacePicker.Types';

/* Workspace choice after sign in (route /workspaces). Only the workspaces in the session appear. */
export function WorkspacePicker({ identity, error, theme, onPick, onLogout, signingOut }: WorkspacePickerProps) {
  const ids = identity?.workspace_ids ?? [];
  return <AuthLayout actions={<>{theme}<Button variant="ghost" onClick={onLogout} disabled={signingOut}
    icon={<LogOut size={16} aria-hidden="true" />}>Sign out</Button></>}
  heading={{ eyebrow: 'YOUR BUSINESS, ORGANIZED', title: 'Choose a workspace',
    lead: 'Select where you’d like to work. Only your assigned workspaces appear here.' }}>
    {error && <ErrorState message={error} />}
    {ids.length > 0 && <div className="flex flex-col gap-3">
      {ids.map((id, index) => <ChoiceCard key={id} icon={<Building2 size={24} />} onClick={() => onPick(id)}
        title={identity?.workspaces?.find(w => w.id === id)?.name ?? `Workspace ${index + 1}`} detail={id} />)}
    </div>}
    {!ids.length && <EmptyState title="No workspace assigned"
      detail="Ask your administrator to assign workspace access. Invitations and role management are still being built." />}
    <Text as="p" size="xs" tone="muted">Demo workspaces are read only. Use your integration workspace to configure stores.</Text>
  </AuthLayout>;
}
