import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { FeeMapping } from '.';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const FEES = { pnl_lines: ['payment_fee', 'other', 'unclassified'], timezone: 'Asia/Kolkata', items: [
  { id: 'f1', channel: 'shopify', fee_code: 'PlatformAdjustmentFee', pnl_line: 'unclassified', revision: 1, events: 4,
    totals: [inr('-123.4500')], last_posted: '2026-10-15T06:30:00+00:00', classified_at: null },
] };

const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
  return new Response(JSON.stringify(FEES), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

describe('Fee mapping (SCR-032)', () => {
  it('flags unclassified codes and saves the chosen line with the revision', async () => {
    render(<FeeMapping {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: /PlatformAdjustmentFee/ });
    expect(screen.getByText('1 unclassified (still counted in totals)')).toBeDefined();
    expect(screen.getByText('-₹123.45')).toBeDefined();
    expect(screen.getByText(/15 Oct 2026, 12:00 IST/)).toBeDefined();   // 06:30 UTC in Asia/Kolkata
    fireEvent.change(screen.getByLabelText('P&L line for PlatformAdjustmentFee'), { target: { value: 'other' } });
    fireEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toBe('/api/v1/fee-taxonomy/f1');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ revision: 1, pnl_line: 'other' });
  });

  it('read-only disables the line picker and hides save', async () => {
    render(<FeeMapping {...base} readOnly />);
    await screen.findByRole('rowheader', { name: /PlatformAdjustmentFee/ });
    expect((screen.getByLabelText('P&L line for PlatformAdjustmentFee') as HTMLSelectElement).disabled).toBe(true);
    expect(screen.queryByRole('button', { name: /Save/ })).toBeNull();
  });

  it('passes axe', async () => {
    const { container } = render(<FeeMapping {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: /PlatformAdjustmentFee/ });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
