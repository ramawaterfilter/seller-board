import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Metrics } from '../../../services/profit';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { geoOf, regionName } from '../../../utils/geo';
import { Regions } from '.';

const money = (amount: string) => ({ amount, currency: 'INR' });
const metrics = (over: Partial<Metrics> = {}): Metrics => ({
  sales: money('1000.0000'), net_sales: money('850.0000'), ad_cost: money('10.0000'), expenses: money('0.0000'),
  cogs: money('300.0000'), gross_profit: money('400.0000'), net_profit: money('390.0000'), np_margin: '0.4588',
  gp_margin: '0.4706', roi: '1.3000', roas: '100.0000', poas: '39.0000', mer: '100.0000', tacos: '0.0100',
  aov: '500.0000', asp: '500.0000', pct_refunds: null, orders: 2, units: 3, returned_units: 0, flags: [], status: 'fresh', ...over,
});
const envelope = { currency: 'INR', from: '2026-09-01', to: '2026-10-20', data_as_of: null, fx_rate_ids: [],
  stores: [{ id: 's1', name: 'Shopify India (SYNTH)', market: 'IN', currency: 'INR' }] };
const ORDER = { order_id: 'o1', order_ref: 'SYNTH-IN-20261001-01', placed_at: '2026-10-01T10:15:00+05:30',
  timezone: 'Asia/Kolkata', store: 'Shopify India (SYNTH)', channel: 'shopify', sales_channel: 'online_store',
  payment_method: 'cod', region: 'IN-KA', products: ['Gravity Filter · 17 L'], skus: ['SKU-GF-17L'], status: 'fulfilled',
  refund_state: 'partial', metrics: metrics() };
const PAYLOADS: Record<string, unknown> = {
  regions: { ...envelope, totals: metrics({ orders: 4 }), unallocated: null, items: [
    { key: 'IN-KA', country: 'IN', region: 'KA', detail: 'region', orders: 3, metrics: metrics() },
    { key: 'IN-TN', country: 'IN', region: 'TN', detail: 'region', orders: 1, metrics: metrics({ sales: null, net_profit: money('-5.0000') }) },
    { key: 'UNKNOWN', country: null, region: null, detail: 'unknown', orders: 0, metrics: metrics() },
  ] },
  'order-items': { ...envelope, total: 120, offset: 0, limit: 50, items: [ORDER], unallocated: null, totals: metrics() },
  trends: { ...envelope, metric: 'sales', months: ['2026-09', '2026-10'], forecast_month: null,
    compare: { mode: 'previous', from: '2026-07-13', to: '2026-08-31' }, rows: [
      { key: 'all', label: 'All filtered products', sku: null, values: [money('600.0000'), money('400.0000')],
        total: money('1000.0000'), forecast: null, compare: money('800.0000'), delta: money('200.0000'), delta_pct: '0.2500' },
      { key: 'v1', label: 'Gravity Filter · 17 L', sku: 'SKU-GF-17L', values: [null, money('400.0000')],
        total: money('400.0000'), forecast: null, compare: money('0.0000'), delta: money('400.0000'), delta_pct: null },
    ] },
  pnl: { ...envelope, grain: 'month', basis: 'compat', columns: ['2026-10'], metrics: metrics(),
    compare: { mode: 'yoy', from: '2025-09-01', to: '2025-10-20' },
    rows: [{ line: 'sales', values: [money('1000.0000')], total: money('1000.0000'), compare: money('800.0000'),
      delta: money('200.0000'), delta_pct: '0.2500' }] },
};
const fetchMock = vi.fn(async (url: string) => {
  const endpoint = String(url).split('/profit/')[1].split('?')[0];
  return new Response(JSON.stringify(PAYLOADS[endpoint]), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const withFilter = (node: React.ReactNode) => render(<FilterContext.Provider
  value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>{node}</FilterContext.Provider>);
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined };
const urls = () => fetchMock.mock.calls.map(([u]) => String(u));

describe('REQ-015 Regions (SCR-014)', () => {
  it('lists B2B exports as their own row, never on a map (CALC-111)', async () => {
    const saved = PAYLOADS.regions;
    PAYLOADS.regions = { ...envelope, totals: metrics({ orders: 4 }), unallocated: null, items: [
      { key: 'IN-KA', country: 'IN', region: 'KA', detail: 'region', orders: 3, metrics: metrics() },
      { key: 'EXPORT', country: null, region: null, detail: 'export', orders: 1, metrics: metrics() },
    ] };
    try {
      expect(regionName('EXPORT')).toBe('Export');
      expect(geoOf('EXPORT')).toBeNull();
      const { container } = withFilter(<Regions {...props} />);
      await screen.findByRole('rowheader', { name: /^Export/ });
      expect(screen.getByText(/B2B export \(no Indian place of supply\)/)).toBeDefined();
      expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
    } finally { PAYLOADS.regions = saved; }
  });

  it('names regions, keeps unknown out of the map and opens a region\'s orders', async () => {
    expect(geoOf('IN-KA')).toBe('IN');
    expect(geoOf('UNKNOWN')).toBeNull();
    expect(regionName('GB-ENG')).toBe('England');
    expect(regionName('DE')).toBe('Germany');
    const { container } = withFilter(<Regions {...props} />);
    await screen.findByRole('rowheader', { name: /Karnataka/ });
    expect(screen.getByRole('rowheader', { name: /Unknown destination/ })).toBeDefined();
    expect(screen.getByRole('button', { name: 'Karnataka: ₹1,000.00' }).getAttribute('data-heat')).toBe('4');
    expect(screen.getByRole('button', { name: 'Tamil Nadu: amount unavailable' }).getAttribute('data-heat')).toBe('unavailable');
    expect((screen.getByRole('button', { name: 'Kerala: no matching records' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Net profit' }));
    expect(screen.getByRole('button', { name: 'Tamil Nadu: -₹5.00' }).getAttribute('data-heat')).toContain('neg-');
    fireEvent.click(screen.getByRole('button', { name: /View orders for Karnataka/ }));
    await screen.findByRole('rowheader', { name: 'SYNTH-IN-20261001-01' });
    expect(urls().some(u => u.includes('/profit/order-items?') && u.includes('region=IN-KA'))).toBe(true);
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
