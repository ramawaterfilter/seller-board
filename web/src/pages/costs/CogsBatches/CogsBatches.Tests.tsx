import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CogsBatches } from '.';
import { withDirectory } from '../../../test/withDirectory';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const BATCHES = {
  variant: { id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack', cogs_method: 'period' },
  items: [{ id: 'b1', variant_id: 'v1', store_id: null, method: 'period', receipt_date: '2026-09-21',
    unit_cost: inr('560.0000'), comment: 'SYNTH quarterly batch', source: 'manual', revision: 3 }],
};
const PRODUCTS = { as_of: '2026-12-14', items: [
  { product_id: 'p1', variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack', tags: [],
    hidden: false, cogs_method: 'period', current_unit_cost: inr('560.0000'), current_since: '2026-09-21', batches: 2,
    units_sold: 320, units_without_cogs: 120, cogs_status: 'partial' },
] };

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
  return new Response(JSON.stringify(String(url).includes('/cost-batches') ? BATCHES : PRODUCTS), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

describe('COGS batches (SCR-021)', () => {
  it('adds a batch with the amount as typed (string), CSRF and workspace headers', async () => {
    render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />,
      { wrapper: withDirectory('INR') });
    await screen.findByText('2026-09-21');
    const form = screen.getByRole('form', { name: 'Add cost batch' });
    fireEvent.change(form.querySelector('input[type=date]')!, { target: { value: '2026-06-01' } });
    fireEvent.change(screen.getAllByLabelText('Unit cost')[0], { target: { value: '540.5' } });
    fireEvent.submit(form);
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [url, init] = writes()[0];
    expect(url).toBe('/api/v1/variants/v1/cost-batches');
    expect(init?.headers).toMatchObject({ 'X-Workspace-Id': 'ws-1', 'X-CSRF-Token': 'csrf-1' });
    expect(JSON.parse(String(init?.body))).toEqual(
      { receipt_date: '2026-06-01', unit_cost: '540.5', currency: 'INR', comment: null });
  });

  it('edits with the row revision and deletes only after confirmation', async () => {
    render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />);
    await screen.findByText('2026-09-21');
    fireEvent.click(screen.getByRole('button', { name: 'Edit batch starting 2026-09-21' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ revision: 3, unit_cost: '560.0000' });
    await screen.findByRole('button', { name: 'Delete batch starting 2026-09-21' });
    fireEvent.click(screen.getByRole('button', { name: 'Delete batch starting 2026-09-21' }));
    expect(writes()).toHaveLength(1);   // first click only asks for confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toBe('/api/v1/cost-batches/b1?revision=3');
    expect(writes()[1][1]?.method).toBe('DELETE');
  });

  it.each(['GBP', 'INR'])('defaults a new batch to the workspace reporting currency (%s), never a fixed INR', async cur => {
    render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />,
      { wrapper: withDirectory(cur) });
    await screen.findByText('2026-09-21');
    expect(screen.getByLabelText<HTMLSelectElement>('Currency').value).toBe(cur);
    const form = screen.getByRole('form', { name: 'Add cost batch' });
    fireEvent.change(form.querySelector('input[type=date]')!, { target: { value: '2026-06-01' } });
    fireEvent.change(screen.getByLabelText('Unit cost'), { target: { value: '5' } });
    fireEvent.submit(form);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ currency: cur });
  });

  it('asks for a currency when none is known instead of assuming INR', async () => {
    render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />);
    await screen.findByText('2026-09-21');
    const select = screen.getByLabelText<HTMLSelectElement>('Currency');
    expect(select.value).toBe('');
    expect(select.required).toBe(true);
    expect(select.options[0].textContent).toBe('Choose currency');
  });

  it('read-only hides every write control', async () => {
    render(<CogsBatches {...base} readOnly variantId="v1" onOpenBatches={() => undefined} />);
    await screen.findByText('2026-09-21');
    expect(screen.queryByRole('form', { name: 'Add cost batch' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Edit/ })).toBeNull();
    expect(screen.getByText(/Read only/)).toBeDefined();
  });

  it('lists products to pick when no variant is chosen', async () => {
    const open = vi.fn();
    render(<CogsBatches {...base} readOnly={false} variantId="all" onOpenBatches={open} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Ceramic Candle · Twin Pack · SKU-CANDLE-2' }));
    expect(open).toHaveBeenCalledWith('v1');
  });

  it('passes axe', async () => {
    const { container } = render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />);
    await screen.findByText('2026-09-21');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
