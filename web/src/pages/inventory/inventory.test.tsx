import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER, FilterContext } from '../../shell/filters';
import { InventoryPlanner, ProductSettings, PurchaseOrders, StockHistory } from './Inventory';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const ROW = { warehouse_id: 'w1', warehouse: 'WH-UK-3PL', variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack',
  as_of: '2026-12-14', available: 12, reserved: 2, damaged: 0, incoming: 40, ordered: 0, velocity: '1.7400',
  days_of_cover: '8.0460', days_until_next_order: '-23.9540', lead_days: 32, target_days: 60, reorder_qty: 144,
  status: 'REORDER_NOW', supplier: 'SYNTH Candle Works', unit_cost: inr('560.0000'), stock_value: inr('7840.0000'),
  potential_profit: null, funds_needed: inr('80640.0000'), profit_at_risk: null, oos_days_90: 4,
  missed_profit: inr('2400.0000'), profit_forecast_30: null, flags: [] };
const PO = { id: 'p1', number: 'PO-SYNTH-002', supplier: 'SYNTH Candle Works', supplier_id: 's1', warehouse: 'WH-UK-3PL',
  status: 'shipped', currency: 'INR', freight: inr('2400.0000'), ordered_on: '2026-11-20', expected_on: '2026-12-28', revision: 3,
  lines: [{ id: 'l1', variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle', qty: 120, unit_price: inr('180.0000'),
    shipped_qty: 120, received_qty: 80, discrepancy: null }],
  value: inr('21600.0000'), units: 120, shipped_units: 120, received_units: 80, pct_received: '0.6667' };
const RECON = { warehouse: 'WH-IN-FACTORY', warehouse_id: 'w0', variant_id: 'v2', sku: 'SKU-GF-17L', title: 'Gravity Filter · 17 L',
  open: 300, received: 400, shipped: 520, removed: 0, adjust: 0, close_reported: 177, close_calc: 180, variance: -3,
  status: 'SHRINKAGE_OR_ERROR' };
const routes: [string, unknown][] = [
  ['/inventory/planner', { currency: 'INR', as_of: '2026-12-15', warehouses: [{ id: 'w1', code: 'WH-UK-3PL', name: 'UK 3PL', kind: '3pl', locations: [] }],
    items: [ROW], totals: { stock_value: inr('7840.0000'), funds_needed: inr('80640.0000'), missed_profit: inr('2400.0000'), reorder_now: 1, unknown_value: 0 } }],
  ['/inventory/purchase-orders', { items: [PO] }],
  ['/inventory/suppliers', { items: [{ id: 's1', name: 'SYNTH Candle Works', currency: 'INR', mfg_days: 20, ship_days: 7,
    payment_terms: null, notes: null, revision: 1, open_orders: 1 }] }],
  ['/inventory/warehouses', { items: [{ id: 'w1', code: 'WH-UK-3PL', name: 'UK 3PL', kind: '3pl', stores: [], locations: [] }] }],
  ['/inventory/history', { from: '2026-12-01', to: '2026-12-15', items: [RECON],
    series: [{ day: '2026-12-14', available: 0, reserved: 0 }, { day: '2026-12-15', available: 20, reserved: 1 }] }],
  ['/inventory/products/v1/settings', { variant_id: 'v1', supplier_id: null, mfg_days: 30, ship_days: 10, buffer_days: 5,
    target_days: 60, safety_stock: 0, growth_pct: '0.0000', season: '1.0000', weights: ['0.1500', '0.1500', '0.3000', '0.2500', '0.1500'],
    moq: null, carton: null, pipeline_basis: false, revision: 2 }],
  ['/api/v1/products', { items: [{ variant_id: 'v1', sku: 'SKU-CANDLE-2' }] }],
];
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
  const hit = routes.find(([p]) => String(url).includes(p));
  return new Response(JSON.stringify(hit ? hit[1] : {}), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const withFilter = (node: React.ReactNode) => render(<FilterContext.Provider
  value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>{node}</FilterContext.Provider>);
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET');

describe('REQ-056 / REQ-058 / REQ-102 Inventory planner (SCR-060)', () => {
  it('shows reorder status, cover, stock-outs and opens product settings', async () => {
    const open = vi.fn();
    const { container } = withFilter(<InventoryPlanner {...props} onOpenSettings={open} />);
    const row = await screen.findByRole('row', { name: /Ceramic Candle/ });
    expect(within(row).getByText('Reorder now')).toBeDefined();
    expect(within(row).getByText('8.0')).toBeDefined();
    expect(within(row).getByText('-24 days')).toBeDefined();
    expect(within(row).getByText('4 days out')).toBeDefined();
    expect(screen.getByText('₹80,640.00')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Planning settings for SKU-CANDLE-2' }));
    expect(open).toHaveBeenCalledWith('v1');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('REQ-059 / REQ-086 Purchase orders (SCR-061)', () => {
  it('receives units per line and closes with the revision', async () => {
    const { container } = withFilter(<PurchaseOrders {...props} csrf="c" readOnly={false} />);
    await screen.findByRole('rowheader', { name: /PO-SYNTH-002/ });
    expect(screen.getByText('67% received')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Receive SKU-CANDLE-2 on PO-SYNTH-002'), { target: { value: '40' } });
    fireEvent.click(screen.getByRole('button', { name: 'Receive PO-SYNTH-002' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toContain('/inventory/purchase-orders/p1/receive');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ revision: 3, lines: [{ line_id: 'l1', qty: 40 }] });
    fireEvent.click(screen.getByRole('button', { name: 'Close PO-SYNTH-002' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/purchase-orders/p1/close');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('REQ-062 Stock history (SCR-064)', () => {
  it('flags the variance and shows a stock-out day', async () => {
    withFilter(<StockHistory {...props} />);
    await screen.findByText('-3 shrinkage or error');
    fireEvent.click(screen.getByRole('button', { name: 'Daily stock for SKU-GF-17L in WH-IN-FACTORY' }));
    expect(await screen.findByText('0 · out of stock')).toBeDefined();
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('variant=v2'))).toBe(true));
  });
});

describe('REQ-102 Product settings (SCR-137)', () => {
  it('saves lead-time components and weights with the revision', async () => {
    const { container } = withFilter(<ProductSettings {...props} csrf="c" readOnly={false} variantId="v1" />);
    await screen.findByRole('form', { name: 'Planning settings' });
    fireEvent.change(screen.getByLabelText('Carton size'), { target: { value: '24' } });
    fireEvent.change(screen.getByLabelText('Seasonality coefficient'), { target: { value: '1.3' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Planning settings' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const body = JSON.parse(String(writes()[0][1]?.body));
    expect(writes()[0][1]?.method).toBe('PUT');
    expect(body).toMatchObject({ revision: 2, carton: 24, season: '1.3', moq: null, mfg_days: 30,
      weights: ['0.1500', '0.1500', '0.3000', '0.2500', '0.1500'] });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
