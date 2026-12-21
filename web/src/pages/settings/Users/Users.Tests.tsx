import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Users } from '.';

const USERS = { users: [{ id: 'u1', email: 'maker@example.test', display_name: 'SYNTH Maker', status: 'active',
  mfa_email_enabled: true, last_login: null, role: 'member',
  grants: [{ function_code: 'costing.write', product_scope: '*', market_scope: 'IN' }] }] };
const INVITES = { invitations: [{ id: 'i1', email: 'checker@example.test', role: 'member', grants: [], status: 'pending',
  created_at: '2026-12-10T00:00:00Z', expires_at: '2026-12-17T00:00:00Z', accepted_at: null }] };
const FUNCTIONS = { functions: ['costing.write', 'costing.approve'] };

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method === 'POST' && u.endsWith('/invitations'))
    return new Response(JSON.stringify({ accept_token: 'synthetic-token', email: 'new@example.test', expires_at: '2026-12-23T00:00:00Z' }), { status: 201 });
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = u.endsWith('/users') ? USERS : u.endsWith('/invitations') ? INVITES : u.endsWith('/functions') ? FUNCTIONS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const admin = [{ function_code: '*', product_scope: '*', market_scope: '*' }];
const renderPage = (grants = admin) => render(<Users workspace="ws" csrf="c" grants={grants} preview={false}
  onSessionExpired={() => undefined} />);
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET')
  .map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}')), i?.headers]);
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-006 users and roles (SCR-115)', () => {
  it('lists people and invitations, invites with labelled function checkboxes and CSRF', async () => {
    const { container } = renderPage();
    const row = (await screen.findByRole('rowheader', { name: /SYNTH Maker/ })).closest('tr')!;
    expect(within(row).getByText('Active')).toBeDefined();
    expect(screen.getByRole('rowheader', { name: 'checker@example.test' })).toBeDefined();
    expect(screen.getByText('Maker and checker stay separate')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Invite person' }));
    const form = screen.getByRole('form', { name: 'Invite a person' });
    fireEvent.change(within(form).getByLabelText('E-mail address'), { target: { value: 'new@example.test' } });
    fireEvent.click(within(form).getByRole('checkbox', { name: 'costing.write' }));
    await clean(container);
    fireEvent.submit(form);
    await waitFor(() => expect(writes()[0]?.slice(0, 2)).toEqual(['/api/v1/invitations',
      { email: 'new@example.test', role_name: 'member', grants: [{ function_code: 'costing.write' }] }]));
    expect(writes()[0][2]).toMatchObject({ 'X-CSRF-Token': 'c', 'X-Workspace-Id': 'ws' });
    await screen.findByText('One-time invitation token for new@example.test', { exact: false });
    expect(screen.queryByText('synthetic-token')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Reveal token' }));
    expect(screen.getByText('synthetic-token')).toBeDefined();
  });

  it('saves edited access keeping existing scopes', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit access for SYNTH Maker' }));
    const form = screen.getByRole('form', { name: 'Access for SYNTH Maker' });
    fireEvent.click(within(form).getByRole('checkbox', { name: 'costing.approve' }));
    fireEvent.submit(form);
    await waitFor(() => expect(writes()[0]?.slice(0, 2)).toEqual(['/api/v1/users/u1/grants', { role_name: 'member', grants: [
      { function_code: 'costing.write', product_scope: '*', market_scope: 'IN' },
      { function_code: 'costing.approve', product_scope: '*', market_scope: '*' }] }]));
  });

  it('removes a person from this workspace after confirmation', async () => {
    vi.stubGlobal('confirm', vi.fn(() => true));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Remove SYNTH Maker from this workspace' }));
    await waitFor(() => expect(writes()[0]?.[0]).toBe('/api/v1/users/u1/membership'));
    expect(fetchMock.mock.calls.find(([u]) => String(u).endsWith('/membership'))?.[1]?.method).toBe('DELETE');
    expect(await screen.findByText(/Removed from this workspace/)).toBeDefined();
  });

  it('needs users.manage', async () => {
    renderPage([{ function_code: 'profit.read', product_scope: '*', market_scope: '*' }]);
    expect(await screen.findByText('User management access required')).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
    expect((screen.getByRole('button', { name: 'Invite person' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
