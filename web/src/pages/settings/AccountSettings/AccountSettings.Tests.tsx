import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AccountSettings, describeChange } from '.';

const SETTINGS = { id: 'w1', name: 'SYNTH workspace', reporting_currency: 'INR', fx_policy: 'order', timezone: 'Asia/Kolkata',
  period_start_day: 1, fiscal_year_start_month: 4, demo_mode: false, retention_months: 60, revision: 7 };
const STORES = { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', channel: 'shopify', market: 'IN', currency: 'INR',
  timezone: 'Asia/Kolkata', period_start_day: 1, active: true, legal_entity_id: null, brand_id: null, revision: 3,
  tax_basis: 'inclusive', shipping_policy: 'sum', refund_booking: 'refund_date', refunded_cogs_policy: 'only_restocked',
  pending_returns_unsellable: true }] };
const AUDIT = { items: [{ id: 'a1', occurred_at: '2026-12-01T10:00:00+05:30', action: 'store.update', entity_type: 'store',
  entity_id: 's1', actor_email: 'owner@example.test', actor_kind: 'user', before: { tax_basis: 'inclusive', revision: 2 },
  after: { tax_basis: 'exclusive', revision: 3 }, trace_id: 't1' }], next_before_id: null };
const IN = { store_id: 's1', store_name: 'Shopify India (SYNTH)' };
const PERIODS = { periods: [
  { id: 'p8', ...IN, period_key: '2026-08', starts_at: '2026-08-01T00:00:00+05:30', ends_at: '2026-09-01T00:00:00+05:30',
    is_closed: false, closed_at: null, closed_by: null, close_hash: null, revision: 1 },
  { id: 'p7', ...IN, period_key: '2026-07', starts_at: '2026-07-01T00:00:00+05:30', ends_at: '2026-08-01T00:00:00+05:30',
    is_closed: true, closed_at: '2026-08-03T10:00:00+05:30', closed_by: 'u1', close_hash: 'ab'.repeat(32), revision: 2 },
  { id: 'u7', store_id: 's2', store_name: 'Shopify UK (SYNTH)', period_key: '2026-07',
    starts_at: '2026-07-01T00:00:00+01:00', ends_at: '2026-08-01T00:00:00+01:00',
    is_closed: false, closed_at: null, closed_by: null, close_hash: null, revision: 1 }],
late_postings: [{ ...IN, posted_period_key: '2026-08', original_period_key: '2026-07', lineage: 'ORIGINAL:2026-07',
  orders: 1, restatements: 2, refunds: 1, fees: 0 }] };
const PRIVACY = { items: [{ id: 'p1', kind: 'export', note: null, requested_at: '2026-12-01T10:00:00+05:30', due_by: '2026-12-31' }] };

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method === 'POST' && u.endsWith('/privacy-requests'))
    return new Response(JSON.stringify({ id: 'p2', kind: 'deletion', note: 'x', requested_at: '2026-12-15T00:00:00Z', due_by: '2027-01-14' }), { status: 201 });
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = u.includes('/workspace/settings') ? SETTINGS : u.includes('/stores') ? STORES
    : u.includes('/legal-entities') ? { legal_entities: [] } : u.includes('/brands') ? { brands: [] }
      : u.includes('/drift') ? { period_key: '2026-07', store_name: 'Shopify India (SYNTH)', drift: true, code: 'CLOSED_PERIOD_DRIFT' }
      : u.includes('/periods') ? PERIODS : u.includes('/audit-log') ? AUDIT : u.includes('/privacy-requests') ? PRIVACY : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const admin = [{ function_code: '*', product_scope: '*', market_scope: '*' }];
const renderPage = (grants = admin) => render(<AccountSettings workspace="ws" csrf="c" grants={grants} preview={false}
  onSessionExpired={() => undefined} />);
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET')
  .map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);
const open = async (name: string) => {
  fireEvent.click(await screen.findByRole('tab', { name }));
  return screen.getByRole('tabpanel');
};

describe('REQ-008', () => {
  it('renders the tabs and switches panels', async () => {
    const { container } = renderPage();
    const tabs = await screen.findAllByRole('tab');
    expect(tabs.map(t => t.textContent)).toEqual(['Entity & market', 'Tax', 'Calculation logic', 'Periods', 'Retention', 'Privacy', 'History']);
    expect(screen.getByText('Store directory')).toBeDefined();
    expect(screen.getByText(/Marketplaces tab arrive in a later release/)).toBeDefined();
    await open('Tax');
    expect(screen.getByRole('tab', { name: 'Tax' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByText('Store directory')).toBeNull();
    await clean(container);
  });

  it('saves the tax basis with the store revision', async () => {
    const { container } = renderPage();
    const panel = await open('Tax');
    fireEvent.change(within(panel).getByRole('combobox', { name: /tax basis/ }), { target: { value: 'exclusive' } });
    fireEvent.click(within(panel).getByRole('button', { name: 'Save tax basis for Shopify India (SYNTH)' }));
    await waitFor(() => expect(writes()).toEqual([['/api/v1/stores/s1', { revision: 3, tax_basis: 'exclusive' }]]));
    expect(within(panel).getByText(/CALC-025/)).toBeDefined();
    await clean(container);
  });

  it('saves calculation logic and disables it without costing.write', async () => {
    const { container } = renderPage();
    const panel = await open('Calculation logic');
    fireEvent.change(within(panel).getByRole('combobox', { name: /multi-product orders/ }), { target: { value: 'highest' } });
    fireEvent.click(within(panel).getByRole('button', { name: /Save shipping rule/ }));
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/stores/s1/shipping-policy', { revision: 3, shipping_policy: 'highest' }]));
    fireEvent.click(await within(screen.getByRole('tabpanel')).findByRole('checkbox', { name: /pending returns/ }));
    fireEvent.click(within(screen.getByRole('tabpanel')).getByRole('button', { name: /Save refund settings/ }));
    await waitFor(() => expect(writes()[1]).toEqual(['/api/v1/stores/s1/refund-settings', { revision: 3,
      refund_booking: 'refund_date', refunded_cogs_policy: 'only_restocked', pending_returns_unsellable: false }]));
    await clean(container);
    cleanup();
    renderPage([{ function_code: 'users.manage', product_scope: '*', market_scope: '*' }]);
    const limited = await open('Calculation logic');
    expect((within(limited).getByRole('button', { name: /Save shipping rule/ }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('REQ-040', () => {
  it('limits retention to 18–120 months and saves it', async () => {
    const { container } = renderPage();
    const panel = await open('Retention');
    const input = within(panel).getByRole('spinbutton', { name: /months/ }) as HTMLInputElement;
    expect([input.min, input.max, input.value]).toEqual(['18', '120', '60']);
    expect(within(panel).getByText(/at most 30 days/)).toBeDefined();
    fireEvent.change(input, { target: { value: '84' } });
    fireEvent.click(within(panel).getByRole('button', { name: /Save retention/ }));
    await waitFor(() => expect(writes()).toEqual([['/api/v1/workspace/settings', { revision: 7, retention_months: 84 }]]));
    await clean(container);
  });

  it('records a deletion request only after confirmation', async () => {
    const { container } = renderPage();
    const panel = await open('Privacy');
    await within(panel).findByText('Data export');
    fireEvent.change(within(panel).getByRole('textbox', { name: /Note/ }), { target: { value: 'x' } });
    fireEvent.click(within(panel).getByRole('button', { name: 'Request deletion' }));
    expect(writes()).toEqual([]);
    fireEvent.click(within(panel).getByRole('button', { name: 'Confirm deletion request' }));
    await waitFor(() => expect(writes()).toEqual([['/api/v1/privacy-requests', { kind: 'deletion', note: 'x' }]]));
    expect(fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')?.[1]?.headers).toMatchObject({ 'X-CSRF-Token': 'c', 'X-Workspace-Id': 'ws' });
    await clean(container);
  });
});

describe('REQ-160', () => {
  it('shows audit rows with a compact change', async () => {
    const { container } = renderPage();
    const panel = await open('History');
    expect(await within(panel).findByText('store.update')).toBeDefined();
    expect(within(panel).getByText('owner@example.test')).toBeDefined();
    expect(within(panel).getByText('tax_basis: inclusive → exclusive; revision: 2 → 3')).toBeDefined();
    expect(fetchMock.mock.calls.some(([u]) => String(u) === '/api/v1/audit-log?limit=50')).toBe(true);
    await clean(container);
  });

  it('caps long changes and ignores unchanged keys', () => {
    expect(describeChange({ a: 1, b: 'x'.repeat(500) }, { a: 1, b: 'y' })).toMatch(/^b: x+… → y$/);
    expect(describeChange(null, null)).toBe('—');
    expect(describeChange({}, Object.fromEntries(Array.from({ length: 50 }, (_, i) => [`k${i}`, i]))).length).toBeLessThanOrEqual(200);
  });
});

describe('REQ-008 store directory', () => {
  it('archives a store with its revision and saves workspace defaults', async () => {
    const { container } = renderPage();
    const row = (await screen.findByRole('rowheader', { name: 'Shopify India (SYNTH)' })).closest('tr')!;
    expect(within(row).getByText('Active')).toBeDefined();
    fireEvent.click(within(row).getByRole('button', { name: 'Archive' }));
    await waitFor(() => expect(writes()).toEqual([['/api/v1/stores/s1', { revision: 3, active: false }]]));
    const defaults = await screen.findByRole('form', { name: 'Workspace defaults' });
    fireEvent.submit(defaults);
    await waitFor(() => expect(writes()[1]).toEqual(['/api/v1/workspace/settings', { revision: 7, name: 'SYNTH workspace',
      reporting_currency: 'INR', fx_policy: 'order', timezone: 'Asia/Kolkata', period_start_day: 1, fiscal_year_start_month: 4 }]));
    await clean(container);
  });
});

describe('REQ-174', () => {
  it('lists the months of each store with lineage, closes, reopens and checks drift', async () => {
    const { container } = renderPage();
    const panel = await open('Periods');
    const months = await within(panel).findByRole('table', { name: 'Months and their close status' });
    await within(months).findAllByRole('rowheader', { name: '2026-07' });
    const july = within(months).getByRole('button', { name: 'Reopen 2026-07 Shopify India (SYNTH)' }).closest('tr')!;
    expect(within(july).getByText('Closed')).toBeDefined();
    expect(within(july).getByText('abababababab')).toBeDefined();
    // the UK store's July is its own month and still open
    const ukJuly = within(months).getByRole('button', { name: 'Close 2026-07 Shopify UK (SYNTH)' }).closest('tr')!;
    expect(within(ukJuly).getByText('Open')).toBeDefined();
    const lineage = within(panel).getByText('ORIGINAL:2026-07').closest('tr')!;
    expect(within(lineage).getByText('Shopify India (SYNTH)')).toBeDefined();
    expect(within(lineage).getByText('2')).toBeDefined(); // restated orders
    fireEvent.click(within(months).getByRole('button', { name: 'Close 2026-08 Shopify India (SYNTH)' }));
    await waitFor(() => expect(writes()).toEqual([['/api/v1/periods/p8/close', { revision: 1 }]]));
    fireEvent.click(within(july).getByRole('button', { name: 'Reopen 2026-07 Shopify India (SYNTH)' }));
    await waitFor(() => expect(writes()[1]).toEqual(['/api/v1/periods/p7/reopen', { revision: 2 }]));
    fireEvent.click(within(july).getByRole('button', { name: 'Check 2026-07 Shopify India (SYNTH) for changes' }));
    expect(await within(panel).findByText(/no longer matches its close hash \(CLOSED_PERIOD_DRIFT\)/)).toBeDefined();
    fireEvent.change(within(panel).getByLabelText('Store'), { target: { value: 's1' } });
    fireEvent.change(within(panel).getByLabelText('Month'), { target: { value: '2026-09' } });
    fireEvent.click(within(panel).getByRole('button', { name: 'Add month' }));
    await waitFor(() => expect(writes()[2]).toEqual(['/api/v1/periods', { period_key: '2026-09', store_id: 's1' }]));
    fireEvent.change(within(panel).getByLabelText('Show store'), { target: { value: 's1' } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/periods?store=s1'))).toBe(true));
    await clean(container);
  });

  it('disables close and reopen without the finance permissions', async () => {
    renderPage([{ function_code: 'users.manage', product_scope: '*', market_scope: '*' }]);
    const panel = await open('Periods');
    const reopen = await within(panel).findByRole('button', { name: 'Reopen 2026-07 Shopify India (SYNTH)' });
    expect((reopen as HTMLButtonElement).disabled).toBe(true);
    expect((within(panel).getByRole('button', { name: 'Add month' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
