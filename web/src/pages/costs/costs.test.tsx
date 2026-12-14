import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

describe('Shipping & payment-fee profiles (SCR-033 / SCR-135, REQ-033, REQ-034, REQ-035)', () => {
  const PROFILES = {
    stores: [{ id: 's1', name: 'Shopify India (SYNTH)', shipping_policy: 'sum', revision: 4 }],
    items: [
      { id: 'pf1', store_id: 's1', variant_id: null, kind: 'shipping', name: 'SYNTH courier', cost_per_unit: inr('60.0000'),
        per_order: null, per_item: null, first_x: null, first_x_rate: null, starts_on: '2026-01-01', ends_on: null, revision: 1 },
      { id: 'pf2', store_id: null, variant_id: null, kind: 'pick_pack', name: 'SYNTH 3PL', cost_per_unit: null,
        per_order: inr('20.0000'), per_item: inr('5.0000'), first_x: 2, first_x_rate: inr('3.0000'),
        starts_on: '2026-01-01', ends_on: null, revision: 2 },
    ] };
  const RULES = { items: [
    { id: 'r1', store_id: null, payment_method: 'cod', name: 'SYNTH COD remittance', mode: 'rule', platform_pct: '0.000000',
      gateway_pct: '0.025000', fixed_fee: inr('10.0000'), starts_on: '2026-01-01', ends_on: null, revision: 3 },
  ] };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const path = String(url);
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      const body = path.includes('/fulfilment-profiles') ? PROFILES : path.includes('/payment-fee-rules') ? RULES
        : path.includes('/return-cost-profiles') ? { items: [] } : path.includes('/stores') ? { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', active: true }] } : PRODUCTS;
      return new Response(JSON.stringify(body), { status: 200 });
    });
  });

  it('lists profiles, adds a pick & pack profile and changes the mixed-order policy', async () => {
    const { ShippingProfiles } = await import('./Fulfilment');
    const { container } = render(<ShippingProfiles {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: 'SYNTH courier' });
    expect(screen.getByRole('rowheader', { name: 'SYNTH 3PL' })).toBeDefined();
    const form = within(screen.getByRole('form', { name: 'Add profile' }));
    fireEvent.change(form.getByLabelText('Type'), { target: { value: 'pick_pack' } });
    fireEvent.change(form.getByLabelText('Name'), { target: { value: 'SYNTH warehouse' } });
    fireEvent.change(form.getByLabelText('Per order'), { target: { value: '15' } });
    fireEvent.change(form.getByLabelText('Per item'), { target: { value: '2.5' } });
    fireEvent.change(form.getByLabelText('Starts on'), { target: { value: '2026-11-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add profile' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ kind: 'pick_pack', name: 'SYNTH warehouse', currency: 'INR',
      store_id: null, starts_on: '2026-11-01', ends_on: null, per_order: '15', per_item: '2.5' });
    fireEvent.change(screen.getByLabelText('Mixed-order shipping for Shopify India (SYNTH)'), { target: { value: 'highest' } });
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/stores/s1/shipping-policy');
    expect(JSON.parse(String(writes()[1][1]?.body))).toEqual({ revision: 4, shipping_policy: 'highest' });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('posts payment-fee percentages as fractions and deletes with the revision', async () => {
    const { PaymentFees } = await import('./Fulfilment');
    const { container } = render(<PaymentFees {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: 'SYNTH COD remittance' });
    expect(screen.getByText('2.50%')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH gateway' } });
    fireEvent.change(screen.getByLabelText('Gateway fee (%)'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Fixed fee per order'), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-01-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add payment-fee rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ payment_method: 'any', mode: 'rule',
      platform_pct: '0', gateway_pct: '0.02', fixed_fee: '3', currency: 'INR', store_id: null });
    fireEvent.click(screen.getAllByRole('button').find(b => b.textContent === 'Delete SYNTH COD remittance')!);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/payment-fee-rules/r1?revision=3');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('is read only in a demo workspace', async () => {
    const { ShippingProfiles } = await import('./Fulfilment');
    render(<ShippingProfiles {...base} readOnly />);
    await screen.findByRole('rowheader', { name: 'SYNTH courier' });
    expect(screen.queryByRole('form', { name: 'Add profile' })).toBeNull();
    expect((screen.getByLabelText('Mixed-order shipping for Shopify India (SYNTH)') as HTMLSelectElement).disabled).toBe(true);
  });
});

describe('Order rules and return costs (SCR-136 / SCR-033, REQ-090, REQ-091)', () => {
  const RULES = {
    items: [{ id: 'x1', store_id: null, rule_type: 'tag', value: 'RTO', retain_costs: true, treat_as_rto: true, revision: 2 },
      { id: 'x2', store_id: null, rule_type: 'status', value: 'cancelled', retain_costs: true, treat_as_rto: false, revision: 5 }],
    observed: { statuses: ['cancelled', 'fulfilled'], channels: ['online_store'], tags: ['COD_CANCELLED', 'RTO'] },
  };
  const RETURNS = { items: [{ id: 'rp1', store_id: null, name: 'SYNTH returns desk', return_ship_per_item: inr('70.0000'),
    proc_per_package: inr('20.0000'), proc_per_item: inr('5.0000'), starts_on: '2026-01-01', ends_on: null, revision: 1,
    surcharges: [{ country: 'DE', amount: inr('150.0000') }] }] };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const path = String(url);
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      const body = path.includes('/order-inclusion-rules') ? RULES : path.includes('/return-cost-profiles') ? RETURNS
        : path.includes('/fulfilment-profiles') ? { items: [], stores: [] }
        : path.includes('/stores') ? { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', active: true }] } : PRODUCTS;
      return new Response(JSON.stringify(body), { status: 200 });
    });
  });

  it('adds a tag rule from observed values, toggles kept costs and keeps RTO costs locked', async () => {
    const { OrderRules } = await import('./Fulfilment');
    const { container } = render(<OrderRules {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: 'cancelled' });
    expect(container.querySelectorAll('#observed-values option')).toHaveLength(2);  // tags
    fireEvent.change(screen.getByLabelText('Value'), { target: { value: 'COD_CANCELLED' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add exclusion rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ rule_type: 'tag', value: 'COD_CANCELLED', store_id: null,
      retain_costs: true, treat_as_rto: false });
    expect((screen.getByLabelText('Kept for RTO') as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('Kept for cancelled'));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/order-inclusion-rules/x2');
    expect(JSON.parse(String(writes()[1][1]?.body))).toEqual({ revision: 5, retain_costs: false });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });

  it('posts a return cost profile with parsed country surcharges', async () => {
    const { ShippingProfiles, parseSurcharges } = await import('./Fulfilment');
    expect(parseSurcharges(' DE 150, FR 90.5 ')).toEqual([{ country: 'DE', amount: '150' }, { country: 'FR', amount: '90.5' }]);
    const { container } = render(<ShippingProfiles {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: 'SYNTH returns desk' });
    const form = screen.getByRole('form', { name: 'Add return cost profile' });
    const field = (label: string) => [...form.querySelectorAll('label')]
      .find(l => l.querySelector('span')?.textContent === label)!.querySelector('input, select')!;
    fireEvent.change(field('Name'), { target: { value: 'SYNTH EU returns' } });
    fireEvent.change(field('Return shipping per item'), { target: { value: '60' } });
    fireEvent.change(field('Country surcharges (optional)'), { target: { value: 'de 150' } });
    fireEvent.change(field('Starts on'), { target: { value: '2026-11-01' } });
    fireEvent.submit(form);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][0]).toContain('/return-cost-profiles');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ name: 'SYNTH EU returns', store_id: null, currency: 'INR',
      starts_on: '2026-11-01', ends_on: null, return_ship_per_item: '60', proc_per_package: '0', proc_per_item: '0',
      surcharges: [{ country: 'DE', amount: '150' }] });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});

describe('Courier actual charges (SCR-033, REQ-092, REQ-183)', () => {
  const STORES = [{ id: 's1', name: 'Shopify India (SYNTH)' }];
  const zero = inr('0.0000');
  const QUEUE = { summary: { unmatched: 1 }, held_invoices: [], items: [{ id: 'c1', invoice_no: 'SYNTH-INV-1',
    invoice_date: '2026-10-12', awb: 'SYNTHAWB404', order_ref: 'NOPE-1', forward_charge: inr('50.0000'),
    return_charge: zero, cod_charge: zero, rto_charge: zero, other_charge: zero, shipment_status: 'delivered',
    match_status: 'unmatched', matched_order: null, revision: 1 }] };
  const mock = (enabled: boolean) => fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    const path = String(url);
    if (init?.method === 'POST') return new Response(JSON.stringify({ rows: 3, duplicates: 0,
      by_status: { matched: 2, unmatched: 1 }, dropped_columns: ['consignee_name'],
      invoices: [{ invoice_no: 'SYNTH-INV-1', footing_status: 'unbalanced', variance: '2.0000', currency: 'INR' }] }), { status: 201 });
    if (init?.method) return new Response(JSON.stringify({}), { status: 200 });
    return new Response(JSON.stringify(path.includes('/courier/status') ? { enabled } : QUEUE), { status: 200 });
  });

  it('explains the switched-off state', async () => {
    mock(false);
    const { CourierActuals } = await import('./Courier');
    render(<CourierActuals {...base} readOnly={false} stores={STORES} />);
    expect(await screen.findByText(/switched off until the provider file layouts are/)).toBeDefined();
    expect(screen.queryByRole('form', { name: 'Import courier invoice' })).toBeNull();
  });

  it('imports a CSV as text, reports held invoices and matches by order reference', async () => {
    mock(true);
    const { CourierActuals } = await import('./Courier');
    const { container } = render(<CourierActuals {...base} readOnly={false} stores={STORES} />);
    await screen.findByRole('rowheader', { name: /SYNTH-INV-1/ });
    fireEvent.change(screen.getByLabelText('Provider code'), { target: { value: 'Courier_B' } });
    const csv = 'awb,invoice_no,invoice_date,forward_charge\nA1,SYNTH-INV-1,2026-10-12,50\n';
    const file = new File([csv], 'synth.csv', { type: 'text/csv' });
    if (!('text' in file)) Object.defineProperty(file, 'text', { value: async () => csv });
    fireEvent.change(screen.getByLabelText('CSV file'), { target: { files: [file] } });
    fireEvent.submit(screen.getByRole('form', { name: 'Import courier invoice' }));
    await screen.findByText('Imported 3 lines');
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ store_id: 's1', provider_code: 'courier_b',
      file_name: 'synth.csv', content: csv });
    expect(screen.getByText(/does not add up/)).toBeDefined();
    fireEvent.change(screen.getByLabelText(/Order reference for SYNTH-INV-1/), { target: { value: '#1001' } });
    fireEvent.click(screen.getByRole('button', { name: 'Match' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/courier/charges/c1');
    expect(JSON.parse(String(writes()[1][1]?.body))).toEqual({ revision: 1, action: 'match', order_ref: '#1001' });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
