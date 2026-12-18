import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ShopifyReporting } from './ShopifyReporting.Component';

const SUMMARY = { catalogue: { variants_created: 1, sku_maps_added: 2 }, inventory: { snapshots: 1, unmapped_locations: ['Pop-up shop'], unmapped_items: 0 },
  orders: { orders_written: 2, orders_unchanged: 0, orders_invalid: 0, refund_rows: 1, unmapped_skus: ['SYNTH-SKU-X'], flags: { SKU_MISSING: 1 } } };
const DAYS = { days: [{ day: '2026-10-05', raw_orders: 1, ledger_orders: 1, matched: true, raw_total: { amount: '2349.0000', currency: 'INR' },
  ledger_total: { amount: '2349.0000', currency: 'INR' } }] };
const GDPR = { items: [{ id: 'g1', topic: 'customers/redact', received_at: '2026-12-15T06:00:00+00:00', due_by: '2027-01-14T06:00:00+00:00', handled_at: null }] };
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url);
  const body = u.endsWith('/normalize') ? SUMMARY : u.endsWith('/reconciliation') ? DAYS : u.endsWith('/gdpr') ? GDPR : { ok: true };
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const STORES = [{ id: 's-in', name: 'Shopify India (SYNTH)', channel: 'shopify', market: 'IN', active: true },
  { id: 's-uk', name: 'Shopify UK (SYNTH)', channel: 'shopify', market: 'GB', active: true }];
const conn = { id: 'c1', country: 'IN', timezone: 'Asia/Kolkata', revision: 3, store_id: null, sync_due: true, normalized_at: null };
const posts = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([u, i]) => [String(u), i?.body ? JSON.parse(String(i.body)) : null]);

describe('REQ-123 Shopify data into reports (SCR-100)', () => {
  it('links only same-market Shopify stores and sends the revision', async () => {
    const changed = vi.fn();
    const { container } = render(<ShopifyReporting c={conn} workspace="ws" csrf="t" stores={STORES} disabled={false} onChanged={changed} onSessionExpired={() => undefined} />);
    expect(screen.queryByRole('option', { name: 'Shopify UK (SYNTH)' })).toBeNull();
    expect(screen.getByText('Shopify sent changes · sync due')).toBeDefined();
    expect((screen.getByRole('button', { name: 'Bring into reports' }) as HTMLButtonElement).disabled).toBe(true);  // not linked yet
    fireEvent.change(screen.getByRole('combobox', { name: 'Reports into store' }), { target: { value: 's-in' } });
    fireEvent.click(screen.getByRole('button', { name: 'Link' }));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(posts()[0]).toEqual(['/api/v1/connectors/shopify/c1/store', { store_id: 's-in', revision: 3 }]);
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('brings raw into reports and shows gaps, the daily check and privacy requests', async () => {
    const { container } = render(<ShopifyReporting c={{ ...conn, store_id: 's-in', sync_due: false }} workspace="ws" csrf="t" stores={STORES} disabled={false}
      onChanged={() => undefined} onSessionExpired={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Bring into reports' }));
    await screen.findByText(/2 orders updated/);
    expect(screen.getByText(/SKUs without a product: SYNTH-SKU-X/)).toBeDefined();
    expect(screen.getByText(/Locations without a warehouse: Pop-up shop/)).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Check raw against reports' }));
    await screen.findByText('Matches');
    fireEvent.click(screen.getByRole('button', { name: 'Privacy requests' }));
    await screen.findByRole('rowheader', { name: 'customers/redact' });
    fireEvent.click(screen.getByRole('button', { name: 'Mark customers/redact handled' }));
    const dialog = await screen.findByRole('dialog', { name: 'Mark customers/redact handled' });
    fireEvent.change(within(dialog).getByLabelText('How was this request handled?'), { target: { value: 'only hashed ids held' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Mark handled' }));
    await waitFor(() => expect(posts()).toContainEqual([expect.stringMatching(/\/gdpr\/g1\/handled$/), { notes: 'only hashed ids held' }]));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });
});
