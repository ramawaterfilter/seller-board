import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Customers } from '.';

const LOOKUPS = { user_id: 'u-maker', entities: [{ id: 'e-in', name: 'Rama Pure Water India (SYNTH)', country: 'IN', state_code: '33', b2b_store_id: 's1', tax_regime: 'GST_SELLER', b2b_currency: 'INR' },
  { id: 'e-gb', name: 'SYNTH Water UK', country: 'GB', state_code: null, b2b_store_id: 's2', tax_regime: 'VAT_SELLER', b2b_currency: 'GBP' }],
  states: [{ code: '33', name: 'Tamil Nadu' }, { code: '29', name: 'Karnataka' }], territories: [{ id: 't1', legal_entity_id: 'e-in', code: 'SOUTH', name: 'South' }],
  salespeople: [], warehouses: [], variants: [{ id: 'v1', sku: 'SKU-GF-17L', title: 'Gravity Filter' }], series: [] };
const PRICE_LISTS = { items: [{ id: 'pl1', legal_entity_id: 'e-in', entity: 'India', code: 'PL-DIST', name: 'Distributor A', currency: 'INR',
  valid_from: '2026-04-01', valid_to: null, revision: 3, customers: 1, items: [{ variant_id: 'v1', sku: 'SKU-GF-17L', min_qty: '1.0000',
    list_price: '1000.0000', currency: 'INR', max_disc_pct: null, valid_from: '2026-04-01', valid_to: null }] }] };
const CUSTOMERS = { unmasked: false, items: [{ id: 'c1', legal_entity_id: 'e-in', entity: 'India', customer_code: 'C-001', legal_name: 'Distributor 0001',
  customer_type: 'distributor', gst_registration_type: 'regular', gstin: '33•••••••••••ZQ', vat_number: null, currency: 'INR', state_code: '33', place_of_supply_default: '33',
  credit_terms_days: 30, credit_limit: '50000.0000', territory: 'South', salesperson: null, posted_invoices: 1, billed_net: '21240.0000',
  last_invoice: '2026-10-05', status: 'active', revision: 1, price_list_id: 'pl1', price_list: 'PL-DIST' }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/lookups') ? LOOKUPS : u.includes('/b2b/customers') ? CUSTOMERS : u.includes('/b2b/price-lists') ? PRICE_LISTS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-106 B2B customers (SCR-122)', () => {
  it('lists masked GSTINs and adds a customer with the entity and state', async () => {
    const { container } = render(<Customers {...props} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    expect(screen.getByText('GSTIN and PAN masked (needs tax identifier access)')).toBeDefined();
    fireEvent.change(screen.getByRole('textbox', { name: 'Code' }), { target: { value: 'c-010' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Legal name' }), { target: { value: 'Dealer 0010' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'GST registration' }), { target: { value: 'unregistered' } });
    await screen.findAllByRole('option', { name: 'PL-DIST · Distributor A' });
    fireEvent.change(screen.getByRole('combobox', { name: 'Price list' }), { target: { value: 'pl1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add customer' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ legal_entity_id: 'e-in', customer_code: 'C-010', gstin: null, gst_registration_type: 'unregistered', price_list_id: 'pl1', currency: 'INR', vat_number: null });
    await noViolations(container);
  });

  it('CC-002: a VAT entity customer gets a VAT number and the store currency instead of GST fields', async () => {
    const { container } = render(<Customers {...props} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Selling entity' }), { target: { value: 'e-gb' } });
    expect(screen.queryByRole('textbox', { name: 'GSTIN' })).toBeNull();
    expect(screen.queryByRole('combobox', { name: 'GST registration' })).toBeNull();
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveProperty('value', 'GBP');
    expect(screen.getByRole('textbox', { name: 'Credit limit (GBP)' })).toBeDefined();
    expect(screen.getByRole('textbox', { name: 'List price (GBP, before VAT)' })).toBeDefined();
    fireEvent.change(screen.getByRole('textbox', { name: 'Code' }), { target: { value: 'uk-d-001' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Legal name' }), { target: { value: 'SYNTH Dealer Ltd' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Type' }), { target: { value: 'dealer' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'VAT number' }), { target: { value: 'GB SYNTH 456' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add customer' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ legal_entity_id: 'e-gb', customer_code: 'UK-D-001', customer_type: 'dealer', currency: 'GBP',
      vat_number: 'GB SYNTH 456', gstin: null, state_code: null, place_of_supply_default: null, gst_registration_type: 'unregistered' });
    await noViolations(container);
  });

  it('CC-002: a VAT entity without a B2B store gets no customer or price list yet (no INR fallback)', async () => {
    const lookups = { ...LOOKUPS, entities: [LOOKUPS.entities[0], { ...LOOKUPS.entities[1], b2b_store_id: null, b2b_currency: null }] };
    fetchMock.mockImplementation(async (url: string) => new Response(JSON.stringify(String(url).includes('/b2b/lookups') ? lookups
      : String(url).includes('/b2b/customers') ? CUSTOMERS : PRICE_LISTS), { status: 200 }));
    render(<Customers {...props} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Selling entity' }), { target: { value: 'e-gb' } });
    expect(await screen.findByText(/Add a B2B store for SYNTH Water UK/)).toBeDefined();
    expect((screen.getByRole('button', { name: 'Add customer' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Add price' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole('option', { name: '' })).toBeNull();
  });

  it('shows a read-only notice and no forms without the maker role', async () => {
    render(<Customers {...props} canWrite={false} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    expect(screen.getByText(/Read only: changes on this screen need the B2B maker role/)).toBeDefined();
    expect(screen.queryByRole('button', { name: 'Add customer' })).toBeNull();
  });

  it('REQ-106 lists price lists, creates one and adds a tier with the revision (F-M01)', async () => {
    const { container } = render(<Customers {...props} />);
    await screen.findByRole('rowheader', { name: /Distributor A/ });
    expect(screen.getByText('SKU-GF-17L from 1.0000: ₹1,000.00')).toBeDefined();
    const pick = (name: string, value: string) => fireEvent.change(screen.getByRole('combobox', { name }), { target: { value } });
    const type = (name: string, value: string) => fireEvent.change(screen.getByRole('textbox', { name }), { target: { value } });
    type('List code', 'pl-inst');
    type('List name', 'Institutions');
    fireEvent.change(screen.getByLabelText('Valid from'), { target: { value: '2026-04-01' } });
    pick('Product', 'v1');
    type('From quantity', '10');
    type('List price (INR, before GST)', '900');
    fireEvent.click(screen.getByRole('button', { name: 'Add price' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toEqual(['/api/v1/b2b/price-lists', { legal_entity_id: 'e-in', code: 'PL-INST', name: 'Institutions',
      currency: 'INR', valid_from: '2026-04-01', valid_to: null, items: [{ variant_id: 'v1', min_qty: '10', list_price: '900' }] }]);
    pick('Add to list', 'pl1');
    expect(screen.queryByRole('textbox', { name: 'List code' })).toBeNull();
    pick('Product', 'v1');
    type('From quantity', '10');
    type('List price (INR, before GST)', '880');
    fireEvent.click(screen.getByRole('button', { name: 'Add price' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toBe('/api/v1/b2b/price-lists/pl1');
    expect(writes()[1][1]).toMatchObject({ revision: 3, code: 'PL-DIST', items: [
      { variant_id: 'v1', min_qty: '1.0000', list_price: '1000.0000' }, { variant_id: 'v1', min_qty: '10', list_price: '880' }] });
    await noViolations(container);
  });
});
