import { Database, ShieldCheck } from 'lucide-react';
import type { Grant, Identity } from '../api';
import { EmptyState } from '../components/ui';

/* Signed-in person's session and permission scopes (not a register screen; reached
   from the top bar). */
export function MyAccess({ identity, workspace, grants, preview, canManageUsers, onNavigate }: {
  identity: Identity | null; workspace: string; grants: Grant[]; preview: boolean;
  canManageUsers: boolean; onNavigate: (path: string) => void;
}) {
  return <>
    <div className="page-title"><div><h1>My access</h1><p>Your session and active access in this workspace.</p></div></div>
    <section className="panel settings-panel"><h2><ShieldCheck size={20} />Session</h2><dl>
      <dt>Signed in as</dt><dd>{preview ? 'Interface preview' : identity?.display_name || identity?.email}</dd>
      <dt>Authentication</dt><dd>{preview ? 'No authenticated session'
        : identity?.authentication_method === 'password' ? 'Password only (local development)'
          : 'Password + multi-factor verification'}</dd>
      <dt>Workspace</dt><dd>{preview ? 'No workspace selected' : workspace}</dd></dl></section>
    <section className="panel settings-panel"><h2><Database size={20} />Permission scopes</h2>
      {preview ? <EmptyState title="Preview only" detail="Sign in to see permissions returned by the API." />
        : <div className="table-scroll"><table><caption className="sr-only">Your active permission scopes</caption>
          <thead><tr><th scope="col">Function</th><th scope="col">Products</th><th scope="col">Markets</th></tr></thead>
          <tbody>{grants.map((g, index) => <tr key={index}><td>{g.function_code}</td><td>{g.product_scope}</td>
            <td>{g.market_scope}</td></tr>)}</tbody></table>{!grants.length && <p>No active grants.</p>}</div>}
      {!preview && <div className="inline-actions settings-link">
        <button className="primary-button" onClick={() => onNavigate('/settings/account')}>Account settings and stores</button>
        {canManageUsers && <button className="secondary-button" onClick={() => onNavigate('/settings/users')}>
          Manage users and roles</button>}</div>}
    </section>
  </>;
}
