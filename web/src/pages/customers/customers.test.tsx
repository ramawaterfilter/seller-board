import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER, FilterContext } from '../../shell/filters';
import { Cohorts, LtvOverview, RepeatCustomers, ReplenishmentDue } from './Customers';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const base = { currency: 'INR', from: '2026-08-01', to: '2026-10-15', as_of: '2026-12-15', history_from: '2026-06-23',
  history_incomplete: true, unknown_buyer_orders: 2, flags: [] };
const PAYLOADS: Record<string, unknown> = {
  ltv: { ...base, buyer_total: 1, product_windows: ['3', '6', '12', '24'],
    kpis: { customers: 315, new_customers: 120, sales_per_customer: inr('10397.7428'), units_per_customer: '2.9841',
      orders_per_customer: '1.2063', profit_per_customer: null, repurchase_rate: '0.1714', avg_days_between_orders: '21.5000',
      cac: inr('512.3400'), roas: '28.5000', poas: null },
    buyers: [{ buyer: 'BUY-IN-1A2B3C4D', market: 'IN', store: 'Shopify India (SYNTH)', channel: 'shopify', orders: 3, units: 7,
      sales: inr('45000.0000'), profit: null, first_purchase: '2026-07-02', last_purchase: '2026-10-11', label: 'REPEAT_ORDERS' }],
    products: [{ key: 'v1', label: 'Carbon Cartridge · 4 Pack', sku: 'SKU-CARBON-4', windows: {
      3: { buyers: 40, sales_per_buyer: inr('6553.6600'), units_per_buyer: '3.5600', orders_per_buyer: '1.1700',
        profit_per_buyer: inr('2923.8400'), incomplete_history: false },
      24: { buyers: 90, sales_per_buyer: inr('7000.0000'), units_per_buyer: '3.9000', orders_per_buyer: '1.3000',
        profit_per_buyer: null, incomplete_history: true } } }] },
  cohorts: { ...base, metric: 'retention', cohorts: [{ cohort: '2026-09', new_buyers: 18, acquisition_spend: inr('9000.0000'),
    cac: inr('500.0000'), repeat_rate: '1.0000', median_days_to_second: '9.0000', payback_month: 2, payback_flag: null,
    cells: ['1.0000', '0.5000', 'IMMATURE', 'IMMATURE'] }] },
  repeat: { ...base, subscriptions: { source: null, label: 'REPEAT_ORDERS' }, brands: [{ brand: 'RAMA', buyers: 18,
    repeat_buyers: 18, repeat_rate: '1.0000', orders_per_repeat_buyer: '4.6667', sales: inr('883199.4800'),
    repeat_sales: inr('600000.0000'), repeat_share: '0.6793' }] },
  replenishment: { as_of: '2026-12-15', horizon: 30,
    cycles: [{ id: 'c1', variant_id: 'v1', cycle_days: 30, grace_days: 7, revision: 2, sku: 'SKU-CARBON-4', title: 'Carbon Cartridge · 4 Pack' }],
    products: [{ variant_id: 'v1', sku: 'SKU-CARBON-4', title: 'Carbon Cartridge · 4 Pack', cycle_days: 30, grace_days: 7,
      buyers_due: 200, repurchased: 24, repurchase_rate: '0.1200' }],
    due: [{ buyer: 'BUY-IN-1A2B3C4D', market: 'IN', sku: 'SKU-CARBON-4', title: 'Carbon Cartridge · 4 Pack',
      last_purchase: '2026-10-11', due_date: '2026-11-10', status: 'overdue', days: -35 }] },
};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const path = String(url);
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 201 });
  if (path.includes('/api/v1/products')) return new Response(JSON.stringify({ items: [
    { variant_id: 'v1', sku: 'SKU-CARBON-4', title: 'Carbon Cartridge · 4 Pack' },
    { variant_id: 'v2', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack' }] }), { status: 200 });
  const endpoint = path.split('/customers/')[1].split('?')[0];
  return new Response(JSON.stringify(PAYLOADS[endpoint]), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const withFilter = (node: React.ReactNode) => render(<FilterContext.Provider
  value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>{node}</FilterContext.Provider>);
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined };
const urls = () => fetchMock.mock.calls.map(([u]) => String(u));

describe('REQ-052 / REQ-100 LTV overview (SCR-050)', () => {
  it('shows the window set, keeps unknowns explicit and asks for a trailing window', async () => {
    const { container } = withFilter(<LtvOverview {...props} />);
    await screen.findByText('315');
    expect(screen.getByText('17.1%')).toBeDefined();
    expect(screen.getByText(/History starts 2026-06-23/)).toBeDefined();
    expect(screen.getByText(/2 orders without a buyer identity/)).toBeDefined();
    const kpi = screen.getByText('Net profit / customer').parentElement!;
    expect(within(kpi).getByLabelText('unavailable')).toBeDefined();  // null, never 0
    expect(screen.getByRole('rowheader', { name: /BUY-IN-1A2B3C4D/ })).toBeDefined();
    expect(screen.getByText('Incomplete history')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Analysis window'), { target: { value: '12' } });
    await waitFor(() => expect(urls().some(u => u.includes('/customers/ltv?') && u.includes('window=12'))).toBe(true));
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('REQ-053 / REQ-171 Cohorts (SCR-051)', () => {
  it('labels immature months and shows CAC and payback', async () => {
    const { container } = withFilter(<Cohorts {...props} />);
    const row = await screen.findByRole('row', { name: /2026-09/ });
    expect(within(row).getAllByText('Immature')).toHaveLength(1);  // columns stop at the first immature month
    expect(within(row).getByText('₹500.00')).toBeDefined();
    expect(within(row).getByText('50.0%')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Cohort metric'), { target: { value: 'contribution' } });
    await waitFor(() => expect(urls().some(u => u.includes('metric=contribution'))).toBe(true));
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('REQ-172 Repeat customers (SCR-052)', () => {
  it('reports repeat orders and says they are not subscriptions', async () => {
    withFilter(<RepeatCustomers {...props} />);
    await screen.findByRole('rowheader', { name: 'RAMA' });
    expect(screen.getByText(/not subscriptions: no subscription contract source is connected/)).toBeDefined();
    expect(screen.getByText('67.9%')).toBeDefined();
  });
});

describe('REQ-101 Replenishment due (SCR-132)', () => {
  it('adds a cycle with whole-day numbers and lists overdue buyers', async () => {
    const { container } = withFilter(<ReplenishmentDue {...props} csrf="csrf-1" readOnly={false} />);
    await screen.findByText('Overdue 35 days');
    expect(screen.getByText('12.0%')).toBeDefined();
    await screen.findByRole('option', { name: /SKU-CANDLE-2/ });
    expect(screen.queryByRole('option', { name: /SKU-CARBON-4/ })).toBeNull();  // already has a cycle
    fireEvent.change(screen.getByLabelText('Product'), { target: { value: 'v2' } });
    fireEvent.change(screen.getByLabelText('Cycle days'), { target: { value: '90' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add replenishment cycle' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'POST')).toBe(true));
    const post = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')!;
    expect(JSON.parse(String(post[1]?.body))).toEqual({ variant_id: 'v2', cycle_days: 90, grace_days: 14 });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
