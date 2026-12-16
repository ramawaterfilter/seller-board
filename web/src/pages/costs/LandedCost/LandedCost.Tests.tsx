import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LandedCost } from './LandedCost.Layout';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const LANDED = { items: [{ id: 'b1', sku: 'SKU-GF-22L', title: 'Gravity Filter 22 L', receipt_date: '2026-09-01', unit_cost: inr('1010.0000'), currency: 'INR',
  units_received: '100.0000', landed: true, duty_policy: 'in_cogs', cost_status: 'estimate', revision: 2, source: 'manual',
  elements: [{ element: 'purchase', amount: inr('90000.0000'), currency: 'INR', element_date: '2026-09-01', final: false, note: null },
    { element: 'freight', amount: inr('6000.0000'), currency: 'INR', element_date: '2026-09-01', final: false, note: null }] }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = u.includes('/landed-cost') ? LANDED : { items: [] };
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'c', preview: false, readOnly: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-023 / REQ-166 landed cost (SCR-022)', () => {
  it('edits elements in the batch currency and sends decimal strings', async () => {
    const { container } = render(<LandedCost {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit elements of SKU-GF-22L 2026-09-01' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Duty (INR)' }), { target: { value: '4500' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /All amounts final/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save elements' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [url, body] = writes()[0];
    expect(url).toBe('/api/v1/cost-batches/b1/elements');
    expect(body).toMatchObject({ revision: 2, units_received: '100.0000', duty_policy: 'in_cogs' });
    expect(body.elements.map((e: { element: string; amount: string; final: boolean }) => [e.element, e.amount, e.final])).toEqual(
      [['purchase', '90000.0000', true], ['freight', '6000.0000', true], ['duty', '4500', true]]);
    expect(screen.getByText('Estimate')).toBeDefined();
    await clean(container);
  });
});
