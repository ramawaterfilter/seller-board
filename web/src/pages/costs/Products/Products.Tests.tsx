import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Products } from '.';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const PRODUCTS = { as_of: '2026-12-14', items: [
  { product_id: 'p1', variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack', tags: ['consumables'],
    hidden: false, cogs_method: 'period', current_unit_cost: inr('560.0000'), current_since: '2026-09-21', batches: 2,
    units_sold: 320, units_without_cogs: 120, cogs_status: 'partial' },
  { product_id: 'p2', variant_id: 'v2', sku: 'SKU-GF-17L', title: 'Gravity Filter · 17 L', tags: [], hidden: false,
    cogs_method: 'period', current_unit_cost: null, current_since: null, batches: 0, units_sold: 0,
    units_without_cogs: 0, cogs_status: 'missing' },
] };

const fetchMock = vi.fn(async () => new Response(JSON.stringify(PRODUCTS), { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined };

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

  it('passes axe', async () => {
    const { container } = render(<Products {...base} onOpenBatches={() => undefined} />);
    await screen.findByText('Ceramic Candle · Twin Pack');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
