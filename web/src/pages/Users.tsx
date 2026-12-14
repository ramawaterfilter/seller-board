import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { CircleCheck, EyeOff, Eye, RefreshCw, ShieldCheck, TriangleAlert, UserPlus, Users2 } from 'lucide-react';
import { api, ApiError, type Grant } from '../api';
import { EmptyState, ErrorNotice } from '../components/ui';
import { When } from '../components/When';

interface DirectoryUser {
  id: string; email: string; display_name: string; status: 'active' | 'disabled' | 'invited';
  mfa_email_enabled: boolean; last_login: string | null; role: string | null; grants: Grant[];
}
interface Invitation {
  id: string; email: string; role: string; grants: Grant[]; status: string;
  created_at: string; expires_at: string; accepted_at: string | null;
}
interface CreatedInvitation { accept_token: string; email: string; expires_at: string }

const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;

export function Users({ workspace, csrf, grants, preview, onSessionExpired }: {
  workspace: string; csrf: string; grants: Grant[]; preview: boolean; onSessionExpired: () => void;
}) {
  const [people, setPeople] = useState<DirectoryUser[]>([]);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [functions, setFunctions] = useState<string[]>([]);
  const [loading, setLoading] = useState(!preview);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [inviting, setInviting] = useState(false);
  const [created, setCreated] = useState<CreatedInvitation | null>(null);
  const [showToken, setShowToken] = useState(false);
  const [editing, setEditing] = useState<DirectoryUser | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const canManage = grants.some(g => ['*', 'users.manage'].includes(g.function_code) && g.product_scope === '*');
  const headers = { 'X-Workspace-Id': workspace, 'X-CSRF-Token': csrf };

  const reload = useCallback(async (signal?: AbortSignal) => {
    if (preview || !canManage) { setLoading(false); return; }
    try {
      const [directory, pending, catalogue] = await Promise.all([
        api<{ users: DirectoryUser[] }>('/users', { headers: { 'X-Workspace-Id': workspace }, signal }),
        api<{ invitations: Invitation[] }>('/invitations', { headers: { 'X-Workspace-Id': workspace }, signal }),
        api<{ functions: string[] }>('/functions', { headers: { 'X-Workspace-Id': workspace }, signal }),
      ]);
      if (signal?.aborted) return;
      setPeople(directory.users); setInvitations(pending.invitations); setFunctions(catalogue.functions);
    } catch (err) {
      if (signal?.aborted) return;
      if (err instanceof ApiError && err.status === 401) onSessionExpired();
      else setError(err instanceof Error ? err.message : 'Could not load the user directory.');
    } finally { if (!signal?.aborted) setLoading(false); }
  }, [workspace, preview, canManage, onSessionExpired]);

  useEffect(() => {
    const abort = new AbortController();
    void reload(abort.signal);
    return () => abort.abort();
  }, [reload]);

  function failure(err: unknown, fallback: string) {
    if (err instanceof ApiError && err.status === 401) onSessionExpired();
    else setError(err instanceof Error ? err.message : fallback);
  }

  async function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget, values = new FormData(form);
    setBusy('invite'); setError(''); setNotice('');
    try {
      const result = await api<CreatedInvitation>('/invitations', {
        method: 'POST', headers,
        body: JSON.stringify({
          email: String(values.get('email')).trim(),
          role_name: String(values.get('role_name')).trim() || 'member',
          grants: selected.map(code => ({ function_code: code })),
        }),
      });
      form.reset(); setSelected([]); setInviting(false); setCreated(result); setShowToken(false);
      setNotice('Invitation created. No e-mail was sent: pass the one-time token on yourself.');
      await reload();
    } catch (err) { failure(err, 'Could not create the invitation.'); }
    finally { setBusy(''); }
  }

  async function revoke(invitation: Invitation) {
    setBusy(invitation.id); setError(''); setNotice('');
    try {
      await api(`/invitations/${invitation.id}/revoke`, { method: 'POST', headers });
      setNotice('Invitation revoked.');
      await reload();
    } catch (err) { failure(err, 'Could not revoke the invitation.'); }
    finally { setBusy(''); }
  }

  async function saveGrants(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    setBusy(editing.id); setError(''); setNotice('');
    try {
      await api(`/users/${editing.id}/grants`, {
        method: 'PUT', headers,
        body: JSON.stringify({
          role_name: editing.role ?? 'member',
          grants: selected.map(code => {
            const kept = editing.grants.find(g => g.function_code === code);
            return kept ?? { function_code: code, product_scope: '*', market_scope: '*' };
          }),
        }),
      });
      setEditing(null); setNotice('Access updated. The change is recorded in the audit log.');
      await reload();
    } catch (err) { failure(err, 'Could not update access.'); }
    finally { setBusy(''); }
  }

  async function setStatus(person: DirectoryUser, status: 'active' | 'disabled') {
    setBusy(person.id); setError(''); setNotice('');
    try {
      await api(`/users/${person.id}`, { method: 'PATCH', headers, body: JSON.stringify({ status }) });
      setNotice(status === 'disabled' ? 'Access deactivated. They can no longer sign in.' : 'Access re-enabled.');
      await reload();
    } catch (err) { failure(err, 'Could not change access.'); }
    finally { setBusy(''); }
  }

  const disabled = preview || !canManage || !!busy;
  return <><div className="page-heading"><div><span className="eyebrow">ACCESS & ROLES</span><h2>Users and roles</h2>
    <p>Function, product and market access for everyone in this workspace.</p></div>
    <button className="primary-button" disabled={disabled} onClick={() => { setInviting(!inviting); setSelected([]); }}>
      <UserPlus size={17} />Invite person</button></div>
    <div className="quality-bar"><ShieldCheck size={18} /><strong>Maker and checker stay separate</strong>
      <span>Approve functions cannot be granted to yourself</span></div>
    {error && <ErrorNotice message={error} retry={() => { setError(''); void reload(); }} />}
    {notice && <div className="connection-notice" role="status"><CircleCheck size={18} />{notice}</div>}
    {created && <section className="panel connection-form" aria-labelledby="invite-token">
      <h2 id="invite-token">One-time invitation token for {created.email}</h2>
      <p>E-mail delivery is not configured in this environment, so nothing was sent. Give this token to
        the person through a channel you trust; it expires and cannot be shown again.</p>
      <code className="credential-instructions">{showToken ? created.accept_token : '•'.repeat(48)}</code>
      <div className="inline-actions">
        <button className="secondary-button" type="button" onClick={() => setShowToken(!showToken)}>
          {showToken ? <EyeOff size={16} /> : <Eye size={16} />}{showToken ? 'Hide token' : 'Reveal token'}</button>
        <button className="text-button" type="button" onClick={() => setCreated(null)}>Done</button>
      </div>
    </section>}
    {preview ? <EmptyState title="Sign in to manage access" detail="Preview shows the interface only and cannot read or change users." />
      : !canManage ? <EmptyState title="User management access required" detail="Ask an administrator for users.manage access in this workspace." />
      : <>{inviting && <section className="panel connection-form" aria-labelledby="invite-heading">
        <h2 id="invite-heading">Invite a person</h2>
        <form onSubmit={invite}>
          <label>E-mail address<input name="email" type="email" required maxLength={254} autoComplete="off" /></label>
          <label>Role name<input name="role_name" defaultValue="member" maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9 _-]*" /></label>
          <FunctionPicker functions={functions} selected={selected} onChange={setSelected} legend="Functions this person may use" />
          <div className="inline-actions">
            <button className="primary-button" disabled={disabled}>Create invitation <RefreshCw size={15} /></button>
            <button className="secondary-button" type="button" onClick={() => setInviting(false)}>Cancel</button>
          </div>
          <p className="tiny">The invitation expires after 7 days. Product and market scope default to the whole workspace
            and can be narrowed when you edit access.</p>
        </form></section>}
      {editing && <section className="panel connection-form" aria-labelledby="edit-heading">
        <h2 id="edit-heading">Access for {editing.display_name}</h2>
        <form onSubmit={saveGrants}>
          <FunctionPicker functions={functions} selected={selected} onChange={setSelected} legend="Functions" />
          <div className="inline-actions">
            <button className="primary-button" disabled={disabled}>Save access</button>
            <button className="secondary-button" type="button" onClick={() => setEditing(null)}>Cancel</button>
          </div>
        </form></section>}
      {loading ? <p role="status" className="panel loading-panel">Loading user directory…</p>
        : !people.length ? <EmptyState title="No users yet" detail="Invite the first person, or run the local workspace setup command." />
        : <section className="panel" aria-labelledby="directory-heading"><h2 id="directory-heading"><Users2 size={19} />People with access</h2>
          <div className="table-scroll"><table><caption className="sr-only">Users in this workspace</caption>
            <thead><tr><th scope="col">Person</th><th scope="col">Role</th><th scope="col">Functions</th>
              <th scope="col">Products</th><th scope="col">Markets</th><th scope="col">MFA</th>
              <th scope="col">Last sign-in</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
            <tbody>{people.map(person => {
              const products = [...new Set(person.grants.map(g => g.product_scope))];
              const markets = [...new Set(person.grants.map(g => g.market_scope))];
              return <tr key={person.id}>
                <td><strong>{person.display_name}</strong><br /><span className="tiny">{person.email}</span></td>
                <td>{person.role ?? '—'}</td>
                <td>{person.grants.map(g => <span className="outline-badge" key={g.function_code}>{g.function_code}</span>)}</td>
                <td>{products.join(', ')}</td><td>{markets.join(', ')}</td>
                <td>{person.mfa_email_enabled ? 'E-mail code' : 'Authenticator only'}</td>
                <td><When value={person.last_login} tz={tz} /></td>
                <td><span className="outline-badge">{person.status}</span></td>
                <td><div className="inline-actions">
                  <button className="text-button" disabled={disabled} onClick={() => {
                    setEditing(person); setSelected(person.grants.map(g => g.function_code));
                  }}>Edit access</button>
                  <button className="text-button" disabled={disabled}
                    onClick={() => void setStatus(person, person.status === 'active' ? 'disabled' : 'active')}>
                    {person.status === 'active' ? 'Deactivate' : 'Re-enable'}</button>
                </div></td></tr>;
            })}</tbody></table></div></section>}
      <section className="panel settings-panel" aria-labelledby="invitations-heading">
        <h2 id="invitations-heading">Pending invitations</h2>
        {!invitations.filter(row => row.status === 'pending' || row.status === 'expired').length
          ? <p className="tiny">No invitations are waiting.</p>
          : <div className="table-scroll"><table><caption className="sr-only">Invitations</caption>
            <thead><tr><th scope="col">E-mail</th><th scope="col">Role</th><th scope="col">Functions</th>
              <th scope="col">Status</th><th scope="col">Expires</th><th scope="col">Actions</th></tr></thead>
            <tbody>{invitations.filter(row => row.status === 'pending' || row.status === 'expired').map(row =>
              <tr key={row.id}><td>{row.email}</td><td>{row.role}</td>
                <td>{row.grants.map(g => <span className="outline-badge" key={g.function_code}>{g.function_code}</span>)}</td>
                <td>{row.status}</td><td><When value={row.expires_at} tz={tz} /></td>
                <td>{row.status === 'pending' && <button className="text-button" disabled={disabled}
                  onClick={() => void revoke(row)}>Revoke</button>}</td></tr>)}</tbody></table></div>}
      </section>
      <div className="info-note"><TriangleAlert size={18} /><span>Invited people can sign in with an e-mail code. Authenticator
        enrolment and per-workspace membership are not built yet, so deactivating a person blocks their sign-in everywhere.</span></div>
    </>}
  </>;
}

function FunctionPicker({ functions, selected, onChange, legend }: {
  functions: string[]; selected: string[]; onChange: (next: string[]) => void; legend: string;
}) {
  return <fieldset className="function-picker"><legend>{legend}</legend>
    <div className="function-grid">{functions.map(code => <label key={code}>
      <input type="checkbox" checked={selected.includes(code)} onChange={event =>
        onChange(event.target.checked ? [...selected, code] : selected.filter(item => item !== code))} />
      <span>{code}</span></label>)}</div></fieldset>;
}
