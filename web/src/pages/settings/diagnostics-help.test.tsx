import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Help } from '../Help';
import { Diagnostics } from './Diagnostics';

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
const CALCS = { register_version: 'v0.3 rev 2', items: [
  { id: 'CALC-014', name: 'Margins (gross & net; denominator setting)', formula: 'margin = Σ profit / Σ sales', golden_vectors: ['GV-017'] },
  { id: 'CALC-015', name: 'ROI', formula: 'roi = Σ net_profit / Σ cogs', golden_vectors: [] }] };

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method === 'POST') return new Response(JSON.stringify({ job_id: 'j3' }), { status: 202 });
  const body = u.includes('/diagnostics/jobs') ? JOBS : u.includes('/diagnostics/freshness') ? FRESH : u.includes('/help/calculations') ? CALCS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = ''; });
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

describe('REQ-155 help (SCR-116)', () => {
  it('lists CALC-014 with its formula in code and filters by search', async () => {
    const { container } = render(<Help {...props} />);
    const article = (await screen.findByRole('heading', { name: 'CALC-014 · Margins (gross & net; denominator setting)' })).closest('article')!;
    expect(article.id).toBe('CALC-014');
    expect(article.querySelector('code')?.textContent).toBe('margin = Σ profit / Σ sales');
    expect(within(article).getByText(/GV-017/)).toBeDefined();
    expect(screen.getByText('Margin')).toBeDefined();
    await clean(container);
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search help' }), { target: { value: 'roi' } });
    expect(screen.queryByRole('heading', { name: /CALC-014/ })).toBeNull();
    expect(screen.getByRole('heading', { name: 'CALC-015 · ROI' })).toBeDefined();
    expect(screen.queryByText('Margin')).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: 'Category' }), { target: { value: 'terms' } });
    expect(screen.queryByRole('heading', { name: /CALC-015/ })).toBeNull();
    expect(screen.getByText('ROI')).toBeDefined();
  });

  it('focuses the article named by #CALC-014', async () => {
    window.location.hash = '#CALC-014';
    render(<Help {...props} />);
    const heading = await screen.findByRole('heading', { name: /CALC-014/ });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });
});
