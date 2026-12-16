import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Bundles } from './Bundles.Layout';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const PRODUCTS = { items: [{ variant_id: 'v-b', sku: 'SYNTH-BUNDLE-1', title: 'Kit' }, { variant_id: 'v-gf', sku: 'SKU-GF-17L', title: 'Filter' },
  { variant_id: 'v-c', sku: 'SKU-CARBON-4', title: 'Cartridges' }] };
const BUNDLES = { items: [{ variant_id: 'v-b', sku: 'SYNTH-BUNDLE-1', title: 'Kit', unit_cost: inr('4500.0000'), components: [
  { variant_id: 'v-gf', sku: 'SKU-GF-17L', title: 'Filter', units: '1.0000', unit_cost: inr('2600.0000') },
  { variant_id: 'v-c', sku: 'SKU-CARBON-4', title: 'Cartridges', units: '2.0000', unit_cost: inr('950.0000') }] }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = u.includes('/bundles') ? BUNDLES : u.includes('/products') ? PRODUCTS : { items: [] };
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'c', preview: false, readOnly: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-025 bundles (SCR-024)', () => {
  it('shows the derived bundle cost and maps components', async () => {
    const { container } = render(<Bundles {...props} />);
    await screen.findByRole('rowheader', { name: /SYNTH-BUNDLE-1/ });
    expect(screen.getByText('₹4,500.00')).toBeDefined();
    fireEvent.change(screen.getByRole('combobox', { name: 'Bundle product' }), { target: { value: 'v-b' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Component 1' }), { target: { value: 'v-c' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Units' }), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save bundle' }));
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/bundles/v-b', { components: [{ variant_id: 'v-c', units: '2' }] }]));
    await clean(container);
  });
});
