import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InvoiceEntry } from '.';

const DOMESTIC = {
  lookups: { user_id: 'u-maker', entities: [{ id: 'e-in', name: 'Rama Pure Water India (SYNTH)', country: 'IN', state_code: '33', b2b_store_id: 's1' }],
    states: [{ code: '33', name: 'Tamil Nadu' }, { code: '29', name: 'Karnataka' }], territories: [], salespeople: [],
    warehouses: [{ id: 'w1', code: 'WH-IN-FACTORY', name: 'Factory' }], variants: [{ id: 'v1', sku: 'SKU-GF-17L', title: 'Gravity Filter' }], series: [] },
  customers: { unmasked: false, items: [{ id: 'c1', legal_name: 'Distributor 0001', customer_code: 'C-001', status: 'active', state_code: '33', place_of_supply_default: '33' },
    { id: 'c2', legal_name: 'Dealer 0002', customer_code: 'C-002', status: 'active', state_code: '29', place_of_supply_default: '29', price_list_id: 'pl1' }] },
};
const QUOTE = { price: { price_list_id: 'pl1', code: 'PL-DIST', name: 'Distributor A', list_price: '900.0000', currency: 'INR', min_qty: '10.0000' } };
const EXPORT = {
  lookups: { user_id: 'u1', entities: [{ id: 'e-in', name: 'India', country: 'IN', state_code: '33', b2b_store_id: 's1' }], states: [],
    territories: [], salespeople: [], warehouses: [{ id: 'w1', code: 'WH-IN-FACTORY', name: 'F' }], variants: [{ id: 'v1', sku: 'SKU-GF-17L', title: 'Filter' }], series: [] },
  customers: { unmasked: true, items: [{ id: 'c1', legal_name: 'Institution 0003', customer_code: 'C-003', status: 'active', state_code: '27', place_of_supply_default: '27' }] },
};
const VAT = {
  lookups: { user_id: 'u1', entities: [{ id: 'e-gb', name: 'SYNTH Water UK', country: 'GB', state_code: null, b2b_store_id: 's2', tax_regime: 'VAT_SELLER', b2b_currency: 'GBP' }],
    states: [], territories: [], salespeople: [], warehouses: [{ id: 'w2', code: 'UK-WH', name: 'UK' }], variants: [{ id: 'v1', sku: 'PKC2', title: 'Candle' }], series: [] },
  customers: { unmasked: true, items: [{ id: 'c9', legal_entity_id: 'e-gb', legal_name: 'SYNTH Dealer Ltd', customer_code: 'UK-D-001', status: 'active', state_code: null, place_of_supply_default: null }] },
};
let data: { lookups: object; customers: object } = DOMESTIC;
let needReason = false;  // the API answers 422 DISCOUNT_REASON_REQUIRED until a reason is sent
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') {
    if (needReason && !JSON.parse(String(init?.body)).discount_reason) return new Response(JSON.stringify({ error: { code: 'DISCOUNT_REASON_REQUIRED',
      message: "A line discount is above the price list's maximum; enter the reason for it.", details: { lines: [1] }, trace_id: 't' } }), { status: 422 });
    return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  }
  const body = u.includes('/b2b/price-lists/quote') ? QUOTE : u.includes('/b2b/lookups') ? data.lookups : u.includes('/b2b/customers') ? data.customers : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); needReason = false; vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-107 invoice entry (SCR-123)', () => {
  beforeEach(() => { data = DOMESTIC; });
  it('saves a draft with decimal-string lines and the discount as a fraction', async () => {
    const saved = vi.fn();
    const { container } = render(<InvoiceEntry {...props} onSaved={saved} />);
    await screen.findByRole('option', { name: /Distributor 0001/ });
    await screen.findByRole('option', { name: /SKU-GF-17L/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c1' } });
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-10-05' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'HSN' }), { target: { value: '842121' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Qty' }), { target: { value: '10' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'List price' }), { target: { value: '1000' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Discount %' }), { target: { value: '12.5' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith('new'));
    const [, body] = writes()[0];
    expect(body.lines[0]).toEqual({ variant_id: 'v1', hsn: '842121', qty: '10', list_price: '1000', disc_pct: '0.125', warehouse_id: 'w1', foc: false });
    expect(body.lines[0]).not.toHaveProperty('tax_code');
    expect(body).toMatchObject({ customer_id: 'c1', doc_date: '2026-10-05', place_of_supply: null, external_ref: null });
    await noViolations(container);
  });

  it('REQ-106 shows the price-list price for an empty list price and leaves it to the server (F-M01)', async () => {
    const saved = vi.fn();
    const { container } = render(<InvoiceEntry {...props} onSaved={saved} />);
    await screen.findByRole('option', { name: /Dealer 0002/ });
    await screen.findByRole('option', { name: /SKU-GF-17L/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c2' } });
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-10-05' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'HSN' }), { target: { value: '842121' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Qty' }), { target: { value: '12' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w1' } });
    expect(await screen.findByText('From price list PL-DIST: ₹900.00 (from qty 10.0000)')).toBeDefined();
    const asked = fetchMock.mock.calls.map(([u]) => String(u)).filter(u => u.includes('/b2b/price-lists/quote')).at(-1);
    expect(asked).toContain('customer_id=c2');
    expect(asked).toContain('qty=12');
    expect(asked).toContain('doc_date=2026-10-05');
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith('new'));
    expect(writes()[0][1].lines[0]).toMatchObject({ variant_id: 'v1', qty: '12', list_price: null });
    await noViolations(container);
  });

  it('REQ-106 asks for a reason when a discount is above the list maximum, then saves with it', async () => {
    needReason = true;
    const saved = vi.fn();
    const { container } = render(<InvoiceEntry {...props} onSaved={saved} />);
    await screen.findByRole('option', { name: /Dealer 0002/ });
    await screen.findByRole('option', { name: /SKU-GF-17L/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c2' } });
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-10-05' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'HSN' }), { target: { value: '842121' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Qty' }), { target: { value: '12' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Discount %' }), { target: { value: '20' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w1' } });
    expect(screen.queryByRole('textbox', { name: /Reason for discount/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    const reason = await screen.findByRole('textbox', { name: /Reason for discount above the list maximum/ });
    expect(screen.getByText(/enter the reason for it/)).toBeDefined();
    expect(saved).not.toHaveBeenCalled();
    fireEvent.change(reason, { target: { value: 'SYNTH launch scheme' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith('new'));
    expect(writes().map(([, b]) => b.discount_reason)).toEqual([null, 'SYNTH launch scheme']);
    await noViolations(container);
  });

  it('shows the read-only note instead of the form without the maker role', () => {
    render(<InvoiceEntry {...props} canWrite={false} onSaved={() => undefined} />);
    expect(screen.getByText(/Read only: changes on this screen need the B2B maker role/)).toBeDefined();
    expect(screen.queryByRole('button', { name: 'Save draft' })).toBeNull();
  });
});

describe('REQ-111 export invoice entry (SCR-123)', () => {
  beforeEach(() => { data = EXPORT; });
  it('sends the currency and document rate for an export under LUT, without a place of supply', async () => {
    render(<InvoiceEntry {...props} onSaved={() => undefined} />);
    await screen.findByRole('option', { name: /Institution 0003/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Supply' }), { target: { value: 'export_lut' } });
    expect(screen.queryByRole('combobox', { name: 'Place of supply' })).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c1' } });
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-07-10' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Rate to INR on invoice date' }), { target: { value: '83.5' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'HSN' }), { target: { value: '8421' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'List price' }), { target: { value: '1000' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ export_mode: 'export_lut', currency: 'USD', fx_rate: '83.5', place_of_supply: null });
  });

  it('sends no rate for an INR export instead of an empty string', async () => {
    render(<InvoiceEntry {...props} onSaved={() => undefined} />);
    await screen.findByRole('option', { name: /Institution 0003/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Supply' }), { target: { value: 'export_igst' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c1' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Invoice currency' }), { target: { value: 'INR' } });
    expect((screen.getByRole('textbox', { name: 'Rate to INR on invoice date' }) as HTMLInputElement).required).toBe(false);
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-07-10' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'HSN' }), { target: { value: '8421' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'List price' }), { target: { value: '1000' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ export_mode: 'export_igst', currency: 'INR', fx_rate: null });
  });
});

describe('REQ-107 VAT entity invoice entry (SCR-123, CC-002)', () => {
  beforeEach(() => { data = VAT; });
  it('asks for a tax code instead of HSN, hides GST-only fields and sends no place of supply', async () => {
    const saved = vi.fn();
    const { container } = render(<InvoiceEntry {...props} onSaved={saved} />);
    await screen.findByRole('option', { name: /SYNTH Dealer Ltd/ });
    await screen.findByRole('option', { name: /PKC2/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c9' } });
    expect(screen.queryByRole('combobox', { name: 'Place of supply' })).toBeNull();
    expect(screen.queryByRole('combobox', { name: 'Supply' })).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'HSN' })).toBeNull();
    expect(screen.getByText('Lines (prices before VAT)')).toBeDefined();
    expect(screen.getByRole('textbox', { name: 'Invoice currency' })).toHaveProperty('value', 'GBP');
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-10-07' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    expect(screen.getByRole('textbox', { name: 'Tax code' })).toHaveProperty('value', 'STD');
    fireEvent.change(screen.getByRole('textbox', { name: 'Qty' }), { target: { value: '2' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'List price' }), { target: { value: '50' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith('new'));
    const [, body] = writes()[0];
    expect(body).toMatchObject({ customer_id: 'c9', doc_date: '2026-10-07', place_of_supply: null, export_mode: null });
    expect(body).not.toHaveProperty('currency');
    expect(body.lines[0]).toEqual({ variant_id: 'v1', tax_code: 'STD', qty: '2', list_price: '50', disc_pct: '0', warehouse_id: 'w2', foc: false });
    await noViolations(container);
  });
});
