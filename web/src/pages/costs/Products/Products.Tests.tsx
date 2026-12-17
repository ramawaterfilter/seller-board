import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Products } from '.';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const PRODUCTS = { as_of: '2026-12-14', items: [
  { product_id: 'p1', product_revision: 3, variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack', tags: ['consumables'],
    hidden: false, cogs_method: 'period', current_unit_cost: inr('560.0000'), current_since: '2026-09-21', batches: 2,
    units_sold: 320, units_without_cogs: 120, cogs_status: 'partial', merged_into: null, merged_from: 0 },
  { product_id: 'p2', product_revision: 1, variant_id: 'v2', sku: 'SKU-GF-17L', title: 'Gravity Filter · 17 L', tags: [], hidden: false,
    cogs_method: 'period', current_unit_cost: null, current_since: null, batches: 0, units_sold: 0,
    units_without_cogs: 0, cogs_status: 'missing', merged_into: null, merged_from: 1 },
  { product_id: 'p3', product_revision: 2, variant_id: 'v3', sku: 'SKU-TEST-1', title: 'Team test kit', tags: [], hidden: true,
    cogs_method: 'period', current_unit_cost: null, current_since: null, batches: 0, units_sold: 4,
    units_without_cogs: 4, cogs_status: 'missing', merged_into: null, merged_from: 0 },
  { product_id: 'p4', product_revision: 1, variant_id: 'v4', sku: 'gid://shopify/ProductVariant/SYNTH1',
    title: 'Filter Cartridges-Subscription plan', tags: [], hidden: false, cogs_method: 'period', current_unit_cost: null,
    current_since: null, batches: 0, units_sold: 6, units_without_cogs: 6, cogs_status: 'missing', merged_from: 0,
    merged_into: { variant_id: 'v2', sku: 'SKU-GF-17L', title: 'Gravity Filter · 17 L', effective_from: '2026-08-01', revision: 2 } },
  { product_id: 'p5', product_revision: 1, variant_id: 'v5', sku: 'gid://shopify/ProductVariant/SYNTH2',
    title: 'Media Refill – Subscription plan', tags: [], hidden: false, cogs_method: 'period', current_unit_cost: null,
    current_since: null, batches: 0, units_sold: 3, units_without_cogs: 3, cogs_status: 'missing', merged_from: 0,
    merged_into: null },
] };

const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => init?.method === 'PATCH'
  ? new Response(JSON.stringify({ product_id: 'p1', hidden: true, revision: 4 }), { status: 200 })
  : init?.method === 'DELETE' ? new Response(null, { status: 204 })
  : init?.method === 'POST' ? new Response(JSON.stringify({ id: 'm1', revision: 1 }), { status: 201 })
  : new Response(JSON.stringify(PRODUCTS), { status: 200 }));
const writes = (method: string) => fetchMock.mock.calls.filter(([, init]) => init?.method === method);
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, readOnly: false, onSessionExpired: () => undefined };

describe('Products (SCR-020)', () => {
  it('shows coverage with text badges and opens the batch editor', async () => {
    const open = vi.fn();
    render(<Products {...base} onOpenBatches={open} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    const candle = screen.getByText('Ceramic Candle · Twin Pack').closest('tr')!;
    expect(candle.textContent).toContain('Some sales without COGS');
    expect(screen.getByText('Gravity Filter · 17 L').closest('tr')!.textContent).toContain('No current COGS');
    expect(screen.getByText('₹560.00')).toBeDefined();
    fireEvent.click(screen.getAllByRole('button', { name: /Cost batches/ })[0]);
    expect(open).toHaveBeenCalledWith('v1');
  });

  it('filters by COGS availability', async () => {
    render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    fireEvent.change(screen.getByLabelText('COGS availability'), { target: { value: 'missing' } });
    expect(screen.queryByText('Ceramic Candle · Twin Pack')).toBeNull();
    expect(screen.getByText('Gravity Filter · 17 L')).toBeDefined();
  });

  it('leaves hidden products out by default and shows them on request (display filter)', async () => {
    render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    expect(screen.queryByText('Team test kit')).toBeNull();
    fireEvent.click(screen.getByLabelText('Show hidden products (1)'));
    expect(screen.getByText('Team test kit').closest('tr')!.textContent).toContain('Hidden');
  });

  it('hides selected products with their revision, CSRF and workspace headers', async () => {
    render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    fireEvent.click(screen.getByLabelText('Select Ceramic Candle · Twin Pack'));
    fireEvent.click(screen.getByRole('button', { name: 'Hide selected (1)' }));
    await vi.waitFor(() => expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'PATCH')).toBe(true));
    const [url, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'PATCH')!;
    expect(url).toBe('/api/v1/products/p1');
    expect(JSON.parse(String(init!.body))).toEqual({ revision: 3, hidden: true });
    expect((init!.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-1');
    expect((init!.headers as Record<string, string>)['X-Workspace-Id']).toBe('ws-1');
  });

  it('offers no hide controls when read only', async () => {
    render(<Products {...base} readOnly onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    expect(screen.queryByLabelText('Select Ceramic Candle · Twin Pack')).toBeNull();
  });

  it('REQ-085 hides merged duplicates by default and shows them with an undo', async () => {
    render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    expect(screen.queryByText('Filter Cartridges-Subscription plan')).toBeNull();
    expect(screen.getByText(/Sales of a merged product count under its target and use the target's cost; closed months are not changed/)).toBeDefined();
    fireEvent.click(screen.getByLabelText('Show merged products (1)'));
    const row = screen.getByText('Filter Cartridges-Subscription plan').closest('tr')!;
    expect(row.textContent).toContain('Merged into SKU-GF-17L');
    fireEvent.click(screen.getByRole('button', { name: /^Undo merge.*Filter Cartridges-Subscription plan/ }));
    await vi.waitFor(() => expect(writes('DELETE')).toHaveLength(1));
    expect(writes('DELETE')[0][0]).toBe('/api/v1/products/variants/v4/merge?revision=2');
  });

  it('REQ-085 merges a duplicate into an unmerged target picked by SKU or title', async () => {
    render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    // a target (merged_from > 0) cannot itself be merged
    expect(screen.queryByRole('button', { name: /^Merge into.*Gravity Filter/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^Merge into.*Media Refill/ }));
    const dialog = screen.getByRole('dialog');
    expect(dialog.textContent).not.toContain('Filter Cartridges-Subscription plan'); // merged: no chains
    fireEvent.change(screen.getByLabelText('Search by SKU or title'), { target: { value: 'gf-17' } });
    expect(screen.queryByRole('button', { name: /SKU-CANDLE-2/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'SKU-GF-17L · Gravity Filter · 17 L' }));
    await vi.waitFor(() => expect(writes('POST')).toHaveLength(1));
    const [url, init] = writes('POST')[0];
    expect(url).toBe('/api/v1/products/variants/v5/merge');
    expect(JSON.parse(String(init!.body))).toEqual({ to_variant_id: 'v2' });
  });

  it('offers no merge controls when read only', async () => {
    render(<Products {...base} readOnly onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    expect(screen.queryByRole('button', { name: /Merge into/ })).toBeNull();
  });

  it('passes axe with the merge picker open', async () => {
    const { container } = render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    fireEvent.click(screen.getByLabelText('Show merged products (1)'));
    fireEvent.click(screen.getByRole('button', { name: /^Merge into.*Media Refill/ }));
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('passes axe', async () => {
    const { container } = render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
