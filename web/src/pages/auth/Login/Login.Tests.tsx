import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Login } from '.';

let mfaStatus = 200;
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (init?.method !== 'POST') throw new Error('sign in only posts');
  if (String(url).endsWith('/auth/login')) return new Response(JSON.stringify({ challenge_id: 'c1', method: 'totp', expires_in: 300 }), { status: 200 });
  return new Response(JSON.stringify(mfaStatus === 200 ? { status: 'authenticated' }
    : { error: { code: 'MFA_INVALID', message: 'The code is not valid.', details: {}, trace_id: 't' } }), { status: mfaStatus });
});
beforeEach(() => { mfaStatus = 200; fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const renderLogin = (onAuthenticated = vi.fn(async () => undefined), preview = vi.fn()) => {
  const view = render(<Login onAuthenticated={onAuthenticated} preview={preview} theme="dark" toggleTheme={() => undefined} />);
  return { ...view, onAuthenticated, preview };
};
const signIn = () => {
  fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'owner@example.test' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic-password' } });
  fireEvent.click(screen.getByRole('button', { name: /Continue/ }));
};

describe('REQ-001 sign in with MFA (SCR-001)', () => {
  it('keeps the mockup copy with the "Sign in" headline and passes axe', async () => {
    const { container } = renderLogin();
    for (const text of ['ONE CLEAR VIEW OF YOUR BUSINESS', 'YOUR WORKSPACE AWAITS', 'Sign in',
      'Enter your email address and password to continue.', 'Preview has no account access or business data.']) {
      expect(screen.getByText(text)).toBeDefined();
    }
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Know where yourprofit comes from.');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('asks for the authenticator code, focuses it, then completes sign in', async () => {
    const { onAuthenticated } = renderLogin();
    signIn();
    await screen.findByRole('heading', { name: 'Verify it’s you' });
    const code = screen.getByLabelText('Authenticator code');
    expect(document.activeElement).toBe(code);
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toMatchObject({ email: 'owner@example.test', method: 'totp' });
    fireEvent.change(code, { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and sign in/ }));
    await waitFor(() => expect(onAuthenticated).toHaveBeenCalledOnce());
  });

  it('shows a wrong code as an alert and can go back', async () => {
    mfaStatus = 400;
    renderLogin();
    signIn();
    const code = await screen.findByLabelText('Authenticator code');
    fireEvent.change(code, { target: { value: '000000' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and sign in/ }));
    expect((await screen.findByRole('alert')).textContent).toContain('The code is not valid.');
    fireEvent.click(screen.getByRole('button', { name: /Back to sign in/ }));
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeDefined();
  });

  it('opens the interface preview', () => {
    const { preview } = renderLogin();
    fireEvent.click(screen.getByRole('button', { name: /Preview the interface/ }));
    expect(preview).toHaveBeenCalledOnce();
  });
});
