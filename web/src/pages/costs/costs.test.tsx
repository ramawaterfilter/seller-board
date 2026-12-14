import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CogsBatches } from './CogsBatches';
import { FeeMapping } from './FeeMapping';
import { Products } from './Products';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const BATCHES = {
  variant: { id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack', cogs_method: 'period' },
  items: [{ id: 'b1', variant_id: 'v1', store_id: null, method: 'period', receipt_date: '2026-09-21',
    unit_cost: inr('560.0000'), comment: 'SYNTH quarterly batch', source: 'manual', revision: 3 }],
};
const PRODUCTS = { as_of: '2026-12-14', items: [
  { product_id: 'p1', variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack', tags: ['consumables'],
    hidden: false, cogs_method: 'period', current_unit_cost: inr('560.0000'), current_since: '2026-09-21', batches: 2,
    units_sold: 320, units_without_cogs: 120, cogs_status: 'partial' },
  { product_id: 'p2', variant_id: 'v2', sku: 'SKU-GF-17L', title: 'Gravity Filter · 17 L', tags: [], hidden: false,
    cogs_method: 'period', current_unit_cost: null, current_since: null, batches: 0, units_sold: 0,
    units_without_cogs: 0, cogs_status: 'missing' },
] };
const FEES = { pnl_lines: ['payment_fee', 'other', 'unclassified'], timezone: 'Asia/Kolkata', items: [
  { id: 'f1', channel: 'shopify', fee_code: 'PlatformAdjustmentFee', pnl_line: 'unclassified', revision: 1, events: 4,
    totals: [inr('-123.4500')], last_posted: '2026-10-15T06:30:00+00:00', classified_at: null },
] };

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const path = String(url);
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
  const body = path.includes('/cost-batches') ? BATCHES : path.includes('/fee-taxonomy') ? FEES : PRODUCTS;
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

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
});

describe('COGS batches (SCR-021)', () => {
  it('adds a batch with the amount as typed (string), CSRF and workspace headers', async () => {
    render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />);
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
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ revision: 3, unit_cost: '560.0000' });
    await screen.findByRole('button', { name: 'Delete' });
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(writes()).toHaveLength(1);   // first click only asks for confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toBe('/api/v1/cost-batches/b1?revision=3');
    expect(writes()[1][1]?.method).toBe('DELETE');
  });

  it('read-only hides every write control', async () => {
    render(<CogsBatches {...base} readOnly variantId="v1" onOpenBatches={() => undefined} />);
    await screen.findByText('2026-09-21');
    expect(screen.queryByRole('form', { name: 'Add cost batch' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(screen.getByText(/Read only/)).toBeDefined();
  });

  it('passes axe', async () => {
    const { container } = render(<CogsBatches {...base} readOnly={false} variantId="v1" onOpenBatches={() => undefined} />);
    await screen.findByText('2026-09-21');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('Fee mapping (SCR-032)', () => {
  it('flags unclassified codes and saves the chosen line with the revision', async () => {
    render(<FeeMapping {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: /PlatformAdjustmentFee/ });
    expect(screen.getByText('1 unclassified (still counted in totals)')).toBeDefined();
    expect(screen.getByText('-₹123.45')).toBeDefined();
    expect(screen.getByText(/Oct 15, 2026, 12:00/)).toBeDefined();   // 06:30 UTC in Asia/Kolkata
    fireEvent.change(screen.getByLabelText('P&L line for PlatformAdjustmentFee'), { target: { value: 'other' } });
    fireEvent.click(screen.getByRole('button', { name: /Save/ }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toBe('/api/v1/fee-taxonomy/f1');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ revision: 1, pnl_line: 'other' });
  });
});

describe('Expenses (SCR-030 / SCR-031)', () => {
  const EXPENSES = { items: [
    { id: 'e1', store_id: null, kind: 'variable', name: 'SYNTH agency fee', category: null, amount: null,
      frequency: null, calc_basis: 'pct_ad_spend', rate: '0.100000', show_under_advertising: true,
      starts_on: '2026-01-01', ends_on: null, revision: 2 },
  ] };
  const STORES = { stores: [{ id: 's1', name: 'Shopify UK (SYNTH)', market: 'UK', active: true }] };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      return new Response(JSON.stringify(String(url).includes('/stores') ? STORES : EXPENSES), { status: 200 });
    });
  });

  it('posts an indirect expense with string amount and frequency', async () => {
    const { Expenses } = await import('./Expenses');
    render(<Expenses {...base} readOnly={false} kind="indirect" />);
    await screen.findByRole('rowheader', { name: /SYNTH agency fee/ });
    const form = screen.getByRole('form', { name: 'Add indirect expense' });
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH rent' } });
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '3100' } });
    fireEvent.change(screen.getByLabelText('Frequency'), { target: { value: 'monthly_amortized' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-10-01' } });
    fireEvent.submit(form);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({
      kind: 'indirect', name: 'SYNTH rent', category: null, store_id: null, starts_on: '2026-10-01',
      ends_on: null, amount: '3100', currency: 'INR', frequency: 'monthly_amortized' });
  });

  it('converts a percentage rate to a fraction for variable rules and edits with the revision', async () => {
    const { Expenses } = await import('./Expenses');
    const { container } = render(<Expenses {...base} readOnly={false} kind="variable" />);
    await screen.findByRole('rowheader', { name: /SYNTH agency fee/ });
    expect(screen.getByText('All stores (allocated by sales)', { selector: 'td' })).toBeDefined();
    expect(screen.getByText('Shown under advertising')).toBeDefined();
    expect(screen.getByText('10.00%')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH commission' } });
    fireEvent.change(screen.getByLabelText('Rate (%)'), { target: { value: '2.5' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-01-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add variable expense rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({
      kind: 'variable', calc_basis: 'pct_of_sales', rate: '0.025', amount: null, currency: null });
    fireEvent.click(screen.getAllByRole('button').find(b => b.textContent === 'Edit SYNTH agency fee')!);
    fireEvent.submit(screen.getByRole('form', { name: 'Edit SYNTH agency fee' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][1]?.method).toBe('PATCH');
    expect(JSON.parse(String(writes()[1][1]?.body))).toMatchObject({ revision: 2, rate: '0.1', show_under_advertising: true });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
