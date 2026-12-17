import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { RefundsReport } from './RefundsReport.Layout';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const REFUNDS = { units: { returned: 4, sold: 244, sellable: 3, pct_refunds: '0.0164', sellable_pct: '0.7500' },
  totals: [{ currency: 'INR', refunded: inr('9996.0000'), cogs_restored: inr('7800.0000'), unsellable_loss: inr('2600.0000') }],
  items: [{ id: 'r1', day: '2026-10-11', store: 'Shopify India (SYNTH)', order: 'gid://shopify/Order/5501', order_ref: '#5501', sku: 'SKU-GF-17L', qty: 1, condition: 'UNSELLABLE',
    reason: 'Customer return', principal: inr('2499.0000'), shipping: inr('0.0000'), tax: inr('0.0000'), unit_cost: inr('2600.0000'),
    cogs_restored: inr('0.0000'), unsellable_loss: inr('2600.0000') }] };
const STORES = { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', channel: 'shopify', refund_booking: 'refund_date', refunded_cogs_policy: 'only_restocked', revision: 4 }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = u.includes('/refunds-report') ? REFUNDS : u.includes('/stores') ? STORES : { items: [] };
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'c', preview: false, readOnly: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-031 / REQ-167 refunds report (SCR-034)', () => {
  it('shows unit-based rates, COGS treatment and changes a store refund setting', async () => {
    const { container } = render(<FilterContext.Provider value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}><RefundsReport {...props} /></FilterContext.Provider>);
    const order = await screen.findByRole('rowheader', { name: /#5501/ });
    expect(order.textContent).not.toContain('gid://');  // the channel id stays in the data, not on screen
    expect(screen.getByText('1.6%')).toBeDefined();
    expect(screen.getByText('Unsellable')).toBeDefined();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Booking for Shopify India (SYNTH)' }), { target: { value: 'order_date' } });
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/stores/s1/refund-settings',
      { revision: 4, refund_booking: 'order_date', refunded_cogs_policy: 'only_restocked' }]));
    await clean(container);
  });
});
