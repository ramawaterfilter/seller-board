import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Eye, EyeOff, UserPlus } from 'lucide-react';
import { api, ApiError } from '../../../services/http';
import { type Grant } from '../../../services/auth';
import { Badge, Button, Checkbox, Input, Text, type BadgeTone, When } from '../../../components/atoms';
import { Field, Notice, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import type { CreatedInvitation, DirectoryUser, Invitation, UsersProps } from './Users.Types';

/* SCR-115 Users and roles: function, product and market access per person. Approve functions are never
   self-granted (maker != checker is enforced by the API; this screen states it). No e-mail is sent. */
const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
const STATUS_TONE: Record<DirectoryUser['status'], BadgeTone> = { active: 'success', disabled: 'neutral', invited: 'info' };
const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const codes = (grants: Grant[]) => <div className="flex flex-col">
  {grants.map(g => <Text key={g.function_code} mono size="xs">{g.function_code}</Text>)}</div>;

export function Users({ workspace, csrf, grants, preview, onSessionExpired }: UsersProps) {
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

  async function removeMembership(person: DirectoryUser) {
    if (!window.confirm(`Remove ${person.display_name} from this workspace? Their account and other workspaces stay as they are; re-invite them to restore access.`)) return;
    setBusy(person.id); setError(''); setNotice('');
    try {
      await api(`/users/${person.id}/membership`, { method: 'DELETE', headers });
      setNotice('Removed from this workspace. Their account still exists; invite them again to restore access.');
      await reload();
    } catch (err) { failure(err, 'Could not remove the person from this workspace.'); }
    finally { setBusy(''); }
  }

  const disabled = preview || !canManage || !!busy;
  const peopleColumns: DataColumn<DirectoryUser>[] = [
    { key: 'person', header: 'Person', rowHeader: true, cell: person => <>
      <Text weight="medium" block>{person.display_name}</Text><Text size="xs" tone="muted" block>{person.email}</Text></> },
    { key: 'role', header: 'Role', cell: person => person.role ?? '—' },
    { key: 'functions', header: 'Functions', cell: person => codes(person.grants) },
    { key: 'products', header: 'Products', cell: person => [...new Set(person.grants.map(g => g.product_scope))].join(', ') },
    { key: 'markets', header: 'Markets', cell: person => [...new Set(person.grants.map(g => g.market_scope))].join(', ') },
    { key: 'mfa', header: 'MFA', cell: person => (person.mfa_email_enabled ? 'E-mail code' : 'Authenticator only') },
    { key: 'login', header: 'Last sign-in', cell: person => <When value={person.last_login} tz={tz} /> },
    { key: 'status', header: 'Status', cell: person => <Badge tone={STATUS_TONE[person.status] ?? 'neutral'}
      label={title(person.status)} /> },
    { key: 'actions', header: 'Actions', cell: person => <div className="flex flex-wrap gap-1">
      <Button variant="ghost" disabled={disabled} aria-label={`Edit access for ${person.display_name}`} onClick={() => {
        setEditing(person); setSelected(person.grants.map(g => g.function_code));
      }}>Edit access</Button>
      <Button variant="ghost" disabled={disabled}
        onClick={() => void setStatus(person, person.status === 'active' ? 'disabled' : 'active')}>
        {person.status === 'active' ? 'Deactivate' : 'Re-enable'}</Button>
      <Button variant="ghost" disabled={disabled} aria-label={`Remove ${person.display_name} from this workspace`}
        onClick={() => void removeMembership(person)}>Remove from workspace</Button>
    </div> },
  ];
  const waiting = invitations.filter(row => row.status === 'pending' || row.status === 'expired');
  const inviteColumns: DataColumn<Invitation>[] = [
    { key: 'email', header: 'E-mail', rowHeader: true, cell: row => row.email },
    { key: 'role', header: 'Role', cell: row => row.role },
    { key: 'functions', header: 'Functions', cell: row => codes(row.grants) },
    { key: 'status', header: 'Status', cell: row => title(row.status) },
    { key: 'expires', header: 'Expires', cell: row => <When value={row.expires_at} tz={tz} /> },
    { key: 'actions', header: 'Actions', cell: row => row.status === 'pending' && <Button variant="ghost" disabled={disabled}
      aria-label={`Revoke invitation for ${row.email}`} onClick={() => void revoke(row)}>Revoke</Button> },
  ];

  return <div className="flex flex-col gap-4">
    {/* The shell already shows the page title and description; only the page action sits here. */}
    <div className="flex justify-end">
      <Button disabled={disabled} icon={<UserPlus size={16} aria-hidden="true" />}
        onClick={() => { setInviting(!inviting); setSelected([]); }}>Invite person</Button>
    </div>
    <Notice><Text weight="medium">Maker and checker stay separate</Text> · Approve functions cannot be granted to yourself</Notice>
    {error && <ErrorState message={error} retry={() => { setError(''); void reload(); }} />}
    {notice && <Notice tone="success">{notice}</Notice>}
    {created && <Panel title={`One-time invitation token for ${created.email}`}
      description="E-mail delivery is not configured in this environment, so nothing was sent. Give this token to the person
        through a channel you trust; it expires and cannot be shown again.">
      <div className="flex flex-col gap-3">
        <Text mono block className="overflow-x-auto whitespace-nowrap">{showToken ? created.accept_token : '•'.repeat(48)}</Text>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" icon={showToken ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
            onClick={() => setShowToken(!showToken)}>{showToken ? 'Hide token' : 'Reveal token'}</Button>
          <Button variant="ghost" onClick={() => setCreated(null)}>Done</Button>
        </div>
      </div>
    </Panel>}
    {preview ? <EmptyState title="Sign in to manage access" detail="Preview shows the interface only and cannot read or change users." />
      : !canManage ? <EmptyState title="User management access required" detail="Ask an administrator for users.manage access in this workspace." />
        : <>
          {inviting && <Panel title="Invite a person" onSubmit={invite} footer="The invitation expires after 7 days. Product and
            market scope default to the whole workspace and can be narrowed when you edit access.">
            <div className="flex flex-col gap-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="E-mail address">{p => <Input {...p} name="email" type="email" required maxLength={254}
                  autoComplete="off" />}</Field>
                <Field label="Role name">{p => <Input {...p} name="role_name" defaultValue="member" maxLength={64}
                  pattern="[A-Za-z0-9][A-Za-z0-9 _-]*" />}</Field>
              </div>
              <FunctionPicker functions={functions} selected={selected} onChange={setSelected} legend="Functions this person may use" />
              <div className="flex flex-wrap gap-2">
                <Button type="submit" disabled={disabled}>Create invitation</Button>
                <Button variant="secondary" onClick={() => setInviting(false)}>Cancel</Button>
              </div>
            </div>
          </Panel>}
          {editing && <Panel title={`Access for ${editing.display_name}`} onSubmit={saveGrants}>
            <div className="flex flex-col gap-4">
              <FunctionPicker functions={functions} selected={selected} onChange={setSelected} legend="Functions" />
              <div className="flex flex-wrap gap-2">
                <Button type="submit" disabled={disabled}>Save access</Button>
                <Button variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
              </div>
            </div>
          </Panel>}
          {loading ? <div role="status"><Text tone="muted">Loading user directory…</Text></div>
            : !people.length ? <EmptyState title="No users yet" detail="Invite the first person, or run the local workspace setup command." />
              : <Panel title="People with access" flush>
                <DataTable caption="Users in this workspace" columns={peopleColumns} rows={people} rowKey={person => person.id} />
              </Panel>}
          <Panel title="Pending invitations" flush>
            <DataTable caption="Invitations" columns={inviteColumns} rows={waiting} rowKey={row => row.id}
              empty={{ title: 'No invitations are waiting' }} />
          </Panel>
          <Notice tone="warning">Deactivate blocks a person's sign-in in every workspace. Remove from workspace ends their
            access here only and keeps their account; invite them again to restore it.</Notice>
        </>}
  </div>;
}

/** Function codes as a grid of labelled checkboxes; the code itself is the visible label. */
function FunctionPicker({ functions, selected, onChange, legend }: {
  functions: string[]; selected: string[]; onChange: (next: string[]) => void; legend: string;
}) {
  return <fieldset className="m-0 flex min-w-0 flex-col gap-2 p-0">
    <legend className="mb-2"><Text weight="medium">{legend}</Text></legend>
    <div className="grid gap-x-4 sm:grid-cols-2 lg:grid-cols-3">{functions.map(code => <Checkbox key={code}
      label={<Text mono>{code}</Text>} checked={selected.includes(code)} onChange={event =>
        onChange(event.target.checked ? [...selected, code] : selected.filter(item => item !== code))} />)}</div>
  </fieldset>;
}
