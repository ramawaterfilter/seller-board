import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowLeft, ArrowRight, ShieldCheck } from 'lucide-react';
import { api } from '../../../services/http';
import { type Challenge } from '../../../services/auth';
import { ThemeToggle as ThemeButton } from '../../../components/molecules/ThemeToggle';
import { Button, Input, Text } from '../../../components/atoms';
import { Field, PasswordInput } from '../../../components/molecules';
import { AuthLayout, ErrorState } from '../../../components/templates';
import type { LoginProps } from './Login.Types';

/* SCR-001 Login & MFA. Copy is the mockup's; owner decisions 2026-12-17: eyebrows kept, headline "Sign in". */
const INTRO = {
  eyebrow: 'ONE CLEAR VIEW OF YOUR BUSINESS', title: 'Know where your', accent: 'profit comes from.',
  lead: 'Bring your channels, costs and operations into one workspace. Make decisions with the full picture.',
  tags: ['Amazon', 'Shopify', 'B2B'], footnote: 'Private workspace · Secure sign in',
};

export function Login({ onAuthenticated, preview, theme, toggleTheme, notice }: LoginProps) {
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const formRef = useRef<HTMLFormElement>(null);
  const focusCode = () => (formRef.current?.elements.namedItem('code') as HTMLInputElement | null)?.focus();
  useEffect(() => { if (challenge) focusCode(); }, [challenge]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true); setError('');
    try {
      if (challenge) {
        await api('/auth/mfa/verify', { method: 'POST', body: JSON.stringify({
          challenge_id: challenge.challenge_id, code: values.get('code'),
        }) });
        form.reset();
        await onAuthenticated();
      } else {
        const next = await api<Challenge | { status: 'authenticated' }>('/auth/login', { method: 'POST', body: JSON.stringify({
          email: String(values.get('email')).trim(), password: values.get('password'), method: 'totp',
        }) });
        form.reset();
        if ('status' in next && next.status === 'authenticated') await onAuthenticated();
        else if ('challenge_id' in next) setChallenge(next);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in could not be completed.');
      if (challenge) { form.reset(); focusCode(); }
    } finally { setBusy(false); }
  }

  return <AuthLayout actions={<ThemeButton theme={theme} toggle={toggleTheme} />} banner={notice} intro={INTRO}
    heading={{
      icon: <ShieldCheck size={24} />, eyebrow: 'YOUR WORKSPACE AWAITS',
      title: challenge ? 'Verify it’s you' : 'Sign in',
      lead: challenge ? 'Enter the six-digit code from your authenticator. This request expires after five minutes.'
        : 'Enter your email address and password to continue.',
    }}
    footer={{ title: 'Rama Commerce Intelligence', detail: 'Local development · Foundation release' }}
    secondary={<>
      <Text as="p" size="xs" tone="muted">{challenge ? 'Email verification is not configured locally.'
        : 'Local setup: use the account created by the initialization script.'}</Text>
      <div className="flex"><Button variant="ghost" onClick={preview} disabled={busy}>
        Preview the interface <ArrowRight size={16} aria-hidden="true" /></Button></div>
      <Text as="p" size="xs" tone="muted">Preview has no account access or business data.</Text>
    </>}>
    {error && <ErrorState message={error} />}
    <form ref={formRef} onSubmit={submit} aria-busy={busy} className="flex flex-col gap-5">
      {challenge ? <Field label="Authenticator code">{p =>
        <Input {...p} name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" minLength={6}
          maxLength={6} required placeholder="000000" className="text-center" />}</Field>
        : <>
          <Field label="Email address">{p =>
            <Input {...p} name="email" type="email" autoComplete="username" required maxLength={254} placeholder="you@example.com" />}</Field>
          <Field label="Password">{p =>
            <PasswordInput {...p} name="password" autoComplete="current-password" required maxLength={1024} />}</Field>
        </>}
      <Button type="submit" fullWidth disabled={busy}>
        {busy ? 'Please wait…' : challenge ? 'Verify and sign in' : 'Continue'}<ArrowRight size={18} aria-hidden="true" /></Button>
      {challenge && <Button variant="ghost" disabled={busy} icon={<ArrowLeft size={16} aria-hidden="true" />}
        onClick={() => { setChallenge(null); setError(''); }}>Back to sign in</Button>}
    </form>
  </AuthLayout>;
}
