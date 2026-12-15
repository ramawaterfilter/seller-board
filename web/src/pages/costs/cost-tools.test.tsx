import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER, FilterContext } from '../../shell/filters';
import { Bundles, CostImport, LandedCost, RefundsReport } from './CostTools';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const LANDED = { items: [{ id: 'b1', sku: 'SKU-GF-22L', title: 'Gravity Filter 22 L', receipt_date: '2026-09-01', unit_cost: inr('1010.0000'), currency: 'INR',
  units_received: '100.0000', landed: true, duty_policy: 'in_cogs', cost_status: 'estimate', revision: 2, source: 'manual',
  elements: [{ element: 'purchase', amount: inr('90000.0000'), currency: 'INR', element_date: '2026-09-01', final: false, note: null },
    { element: 'freight', amount: inr('6000.0000'), currency: 'INR', element_date: '2026-09-01', final: false, note: null }] }] };
const PRODUCTS = { items: [{ variant_id: 'v-b', sku: 'SYNTH-BUNDLE-1', title: 'Kit' }, { variant_id: 'v-gf', sku: 'SKU-GF-17L', title: 'Filter' },
  { variant_id: 'v-c', sku: 'SKU-CARBON-4', title: 'Cartridges' }] };
const BUNDLES = { items: [{ variant_id: 'v-b', sku: 'SYNTH-BUNDLE-1', title: 'Kit', unit_cost: inr('4500.0000'), components: [
  { variant_id: 'v-gf', sku: 'SKU-GF-17L', title: 'Filter', units: '1.0000', unit_cost: inr('2600.0000') },
  { variant_id: 'v-c', sku: 'SKU-CARBON-4', title: 'Cartridges', units: '2.0000', unit_cost: inr('950.0000') }] }] };
const REFUNDS = { units: { returned: 4, sold: 244, sellable: 3, pct_refunds: '0.0164', sellable_pct: '0.7500' },
  totals: [{ currency: 'INR', refunded: inr('9996.0000'), cogs_restored: inr('7800.0000'), unsellable_loss: inr('2600.0000') }],
  items: [{ id: 'r1', day: '2026-10-11', store: 'Shopify India (SYNTH)', order: 'SYNTH-IN-1', sku: 'SKU-GF-17L', qty: 1, condition: 'UNSELLABLE',
    reason: 'Customer return', principal: inr('2499.0000'), shipping: inr('0.0000'), tax: inr('0.0000'), unit_cost: inr('2600.0000'),
    cogs_restored: inr('0.0000'), unsellable_loss: inr('2600.0000') }] };
const STORES = { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', channel: 'shopify', refund_booking: 'refund_date', refunded_cogs_policy: 'only_restocked', revision: 4 }] };
let importReply: object = {};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method === 'POST' && u.endsWith('/cost-import')) return new Response(JSON.stringify(importReply), { status: 200 });
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = u.includes('/landed-cost') ? LANDED : u.includes('/bundles') ? BUNDLES : u.includes('/products') ? PRODUCTS
    : u.includes('/refunds-report') ? REFUNDS : u.includes('/stores') ? STORES : u.includes('/cogs-feeds') ? { items: [] } : { items: [] };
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

describe('REQ-026 / REQ-027 cost import and feeds (SCR-023 / SCR-025)', () => {
  it('applies only after a clean validation of the same content', async () => {
    const { container } = render(<CostImport {...props} />);
    fireEvent.change(screen.getByRole('textbox', { name: 'CSV content' }), { target: { value: 'sku,receipt_date,unit_cost,currency\nX,2026-10-01,1,INR' } });
    importReply = { rows: 1, valid_rows: 0, errors: [{ row: 2, field: 'sku', message: 'No product with this SKU or Shopify id.' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await screen.findByText('No product with this SKU or Shopify id.');
    expect((screen.getByRole('button', { name: 'Apply costs' }) as HTMLButtonElement).disabled).toBe(true);
    importReply = { rows: 1, valid_rows: 1, errors: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Apply costs' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getByRole('textbox', { name: 'Feed name' }), { target: { value: 'SYNTH sheet' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Published CSV address (https)' }), { target: { value: 'https://feeds.example.test/c.csv' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add feed' }));
    await waitFor(() => expect(writes().some(([u]) => u.endsWith('/cogs-feeds'))).toBe(true));
    await clean(container);
  });
});

describe('REQ-031 / REQ-167 refunds report (SCR-034)', () => {
  it('shows unit-based rates, COGS treatment and changes a store refund setting', async () => {
    const { container } = render(<FilterContext.Provider value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}><RefundsReport {...props} /></FilterContext.Provider>);
    await screen.findByRole('rowheader', { name: /SYNTH-IN-1/ });
    expect(screen.getByText('1.6%')).toBeDefined();
    expect(screen.getByText('Unsellable')).toBeDefined();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Booking for Shopify India (SYNTH)' }), { target: { value: 'order_date' } });
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/stores/s1/refund-settings',
      { revision: 4, refund_booking: 'order_date', refunded_cogs_policy: 'only_restocked' }]));
    await clean(container);
  });
});
