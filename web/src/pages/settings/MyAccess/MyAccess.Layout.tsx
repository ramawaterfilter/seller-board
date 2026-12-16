import type { ReactNode } from 'react';
import type { Grant } from '../../../services/auth';
import { Button, Text } from '../../../components/atoms';
import { Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState } from '../../../components/templates';
import type { MyAccessProps } from './MyAccess.Types';

/* Signed-in person's session and permission scopes (not a register screen; reached
   from the top bar). */
const columns: DataColumn<Grant>[] = [
  { key: 'function', header: 'Function', rowHeader: true, cell: g => <Text mono>{g.function_code}</Text> },
  { key: 'products', header: 'Products', cell: g => g.product_scope },
  { key: 'markets', header: 'Markets', cell: g => g.market_scope },
];
const Item = ({ term, children }: { term: string; children: ReactNode }) => <div className="flex flex-col gap-1">
  <dt><Text tone="muted">{term}</Text></dt><dd className="m-0"><Text>{children}</Text></dd></div>;

export function MyAccess({ identity, workspace, grants, preview, canManageUsers, onNavigate }: MyAccessProps) {
  return <div className="flex flex-col gap-4">
    <div className="flex flex-col gap-1">
      <h1 className="m-0"><Text size="lg" weight="medium">My access</Text></h1>
      <Text as="p" tone="muted">Your session and active access in this workspace.</Text>
    </div>
    <Panel title="Session">
      <dl className="m-0 grid gap-4 sm:grid-cols-3">
        <Item term="Signed in as">{preview ? 'Interface preview' : identity?.display_name || identity?.email}</Item>
        <Item term="Authentication">{preview ? 'No authenticated session'
          : identity?.authentication_method === 'password' ? 'Password only (local development)'
            : 'Password + multi-factor verification'}</Item>
        <Item term="Workspace">{preview ? 'No workspace selected' : workspace}</Item>
      </dl>
    </Panel>
    <Panel title="Permission scopes" flush={!preview} footer={!preview && <div className="flex flex-wrap gap-2">
      <Button onClick={() => onNavigate('/settings/account')}>Account settings and stores</Button>
      {canManageUsers && <Button variant="secondary" onClick={() => onNavigate('/settings/users')}>Manage users and roles</Button>}
    </div>}>
      {preview ? <EmptyState title="Preview only" detail="Sign in to see permissions returned by the API." />
        : <DataTable caption="Your active permission scopes" columns={columns} rows={grants}
          rowKey={g => `${g.function_code}:${g.product_scope}:${g.market_scope}`} empty={{ title: 'No active grants' }} />}
    </Panel>
  </div>;
}
