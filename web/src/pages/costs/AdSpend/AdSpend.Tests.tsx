import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AdSpend } from '.';
import { withDirectory } from '../../../test/withDirectory';

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response('{}', { status: 200 }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');
const ACCOUNTS = { items: [{ id: 'a1', name: 'SYNTH Meta India', platform: 'meta_ads', store_id: 'in', store_name: 'Shopify India (SYNTH)',
  currency: 'INR', status: 'active', revision: 1 }], platforms: ['google_ads', 'meta_ads', 'amazon_ads', 'tiktok_ads', 'csv_other'] };
const MONTHS = { items: [{ account_id: 'a1', account_name: 'SYNTH Meta India', store_id: 'in', month: '2026-10',
  total: { amount: '18231.9300', currency: 'INR' }, days: 31, source: 'estimate', estimate: true, api_days: false }] };
const STORES = { stores: [{ id: 'in', name: 'Shopify India (SYNTH)', market: 'IN', active: true }] };
const IMPORTED = { rows: 1, valid_rows: 0, errors: [{ row: 2, field: 'account', code: 'UNKNOWN_ACCOUNT', message: 'No manual ad account with this name or id.' }] };

beforeEach(() => {
  fetchMock.mockClear();
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    const u = String(url);
    if (u.includes('/ad-spend/import')) return new Response(JSON.stringify(IMPORTED), { status: 200 });
    if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ month: '2026-10',
      total: { amount: '18231.9300', currency: 'INR' }, written_days: 31, unchanged_days: 0, superseded_days: 0 }), { status: 200 });
    const body = u.includes('/stores') ? STORES : u.includes('/ad-spend/months') ? MONTHS : ACCOUNTS;
    return new Response(JSON.stringify(body), { status: 200 });
  });
});

describe('REQ-117 manual ad spend (SCR-030 tab, CALC-079)', () => {
  it('lists accounts and months with the est. label and the double-count note, and passes axe', async () => {
    const { container } = render(<AdSpend {...base} readOnly={false} />, { wrapper: withDirectory('INR') });
    await screen.findAllByRole('rowheader', { name: 'SYNTH Meta India' });
    expect(screen.getByText(/delete that expense, or it counts twice/)).toBeDefined();
    expect(screen.getAllByText('est.').length).toBeGreaterThan(0);
    expect(screen.getByText('Manual (estimate)')).toBeDefined();
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('adds an account with the store currency and saves a monthly total as a 4-dp string', async () => {
    render(<AdSpend {...base} readOnly={false} />, { wrapper: withDirectory('USD', [{ id: 'in', name: 'Shopify India (SYNTH)', currency: 'INR' }]) });
    await screen.findByRole('option', { name: 'Shopify India (SYNTH)' });
    fireEvent.change(screen.getByLabelText('Account name'), { target: { value: 'SYNTH Google India' } });
    fireEvent.change(screen.getByLabelText('Store'), { target: { value: 'in' } });
    expect(screen.getByLabelText<HTMLSelectElement>('Account currency').value).toBe('INR');
    fireEvent.submit(screen.getByRole('form', { name: 'Add ad account' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ name: 'SYNTH Google India', platform: 'google_ads', store_id: 'in', currency: 'INR' });

    fireEvent.change(screen.getByLabelText('Ad account'), { target: { value: 'a1' } });
    fireEvent.change(screen.getByLabelText('Month'), { target: { value: '2026-10' } });
    fireEvent.change(screen.getByLabelText('Total spend'), { target: { value: '18231.93' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Monthly total' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/ad-spend/accounts/a1/months/2026-10');
    expect(writes()[1][1]?.method).toBe('PUT');
    expect(JSON.parse(String(writes()[1][1]?.body))).toEqual({ amount: '18231.93' });
    await screen.findByText(/31 days written/);
  });

  it('validates a CSV before applying and shows row problems', async () => {
    render(<AdSpend {...base} readOnly={false} />, { wrapper: withDirectory('INR') });
    await screen.findAllByRole('rowheader', { name: 'SYNTH Meta India' });
    fireEvent.change(screen.getByLabelText('CSV content'), { target: { value: 'date,account,amount,currency\n2026-10-01,SYNTH x,1,INR' } });
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Apply spend' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await screen.findByText('No manual ad account with this name or id.');
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ mode: 'validate_only' });
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Apply spend' }).disabled).toBe(true);
  });

  it('deletes an entered month after confirmation', async () => {
    render(<AdSpend {...base} readOnly={false} />, { wrapper: withDirectory('INR') });
    await screen.findByText('Manual (estimate)');
    fireEvent.click(screen.getAllByRole('button').find(b => b.textContent === 'Delete SYNTH Meta India 2026-10')!);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toContain('/ad-spend/accounts/a1/months/2026-10');
    expect(writes()[0][1]?.method).toBe('DELETE');
  });
});
