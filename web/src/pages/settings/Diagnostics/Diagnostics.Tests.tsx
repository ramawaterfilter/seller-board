import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Diagnostics } from '.';

const JOBS = { as_of: '2026-12-15T06:00:00+00:00', items: [
  { id: 'j1', connector_id: 'c1', connector_name: 'Shopify India (SYNTH)', store_id: 's1', store_name: 'SYNTH Store IN', job_type: 'orders',
    state: 'failed', queued_at: '2026-12-15T05:00:00+00:00', started_at: '2026-12-15T05:00:05+00:00', finished_at: '2026-12-15T05:01:10+00:00',
    duration_seconds: 65, records: 0, error_code: 'PROVIDER_TIMEOUT' },
  { id: 'j2', connector_id: 'c1', connector_name: 'Shopify India (SYNTH)', store_id: 's1', store_name: 'SYNTH Store IN', job_type: 'refunds',
    state: 'succeeded', queued_at: '2026-12-15T04:00:00+00:00', started_at: '2026-12-15T04:00:02+00:00', finished_at: '2026-12-15T04:00:20+00:00',
    duration_seconds: 18, records: 42, error_code: null }] };
const FRESH = { as_of: '2026-12-15T06:00:00+00:00', max_age_hours: 24, stores: [{ store_id: 's1', store_name: 'SYNTH Store IN', channel: 'shopify',
  timezone: 'Asia/Kolkata', sources: [
    { source: 'orders', last: '2026-12-15T05:00:00+00:00', age_hours: '1.0', status: 'FRESH' },
    { source: 'fees', last: '2026-12-13T05:00:00+00:00', age_hours: '49.0', status: 'STALE' },
    { source: 'ad_spend', last: null, age_hours: null, status: 'MISSING' }] }],
  workspace: [{ source: 'fx_rates', last: '2026-12-15T00:00:00+00:00', age_hours: '6.0', status: 'FRESH' }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method === 'POST') return new Response(JSON.stringify({ job_id: 'j3' }), { status: 202 });
  const body = u.includes('/diagnostics/jobs') ? JOBS : u.includes('/diagnostics/freshness') ? FRESH : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'csrf-1', grants: [], preview: false, onSessionExpired: () => undefined };
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-156 diagnostics (SCR-114)', () => {
  it('lists jobs with the error code only and retries a failed sync with CSRF', async () => {
    const { container } = render(<Diagnostics {...props} />);
    const row = (await screen.findByText('PROVIDER_TIMEOUT')).closest('tr')!;
    expect(within(row).getByText('Failed')).toBeDefined();
    expect(within(row).getByText('Details redacted')).toBeDefined();
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/v1/diagnostics/jobs?days=7');
    await clean(container);
    fireEvent.click(within(row).getByRole('button', { name: /Retry orders sync/ }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'POST')).toBe(true));
    const [url, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')!;
    expect(url).toBe('/api/v1/connectors/shopify/c1/sync');
    expect((init?.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-1');
    await screen.findByText('Sync queued for Shopify India (SYNTH).');
    expect(fetchMock.mock.calls.filter(([u]) => String(u).includes('/diagnostics/jobs')).length).toBeGreaterThan(1);
    fireEvent.change(screen.getByRole('combobox', { name: 'Status' }), { target: { value: 'failed' } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u) === '/api/v1/diagnostics/jobs?days=7&state=failed')).toBe(true));
  });

  it('shows Missing for a null source and never 0', async () => {
    const { container } = render(<Diagnostics {...props} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Freshness' }));
    const row = (await screen.findByRole('rowheader', { name: 'Ad spend' })).closest('tr')!;
    expect(within(row).getAllByText('Missing').length).toBe(2);
    expect(within(row).getByText('—')).toBeDefined();
    expect(row.textContent).not.toMatch(/\b0\b/);
    expect(screen.getByRole('rowheader', { name: 'FX rates' })).toBeDefined();
    await clean(container);
  });
});

describe('REQ-175 stale data (SCR-114)', () => {
  it('labels a STALE source as Stale with its last update', async () => {
    render(<Diagnostics {...props} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Freshness' }));
    const row = (await screen.findByRole('rowheader', { name: 'Fees' })).closest('tr')!;
    expect(within(row).getByText('Stale')).toBeDefined();
    expect(within(row).getByText(/since/)).toBeDefined();
    expect(within(row).getByText('49.0 h')).toBeDefined();
  });
});
