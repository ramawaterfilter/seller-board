import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InvoiceEntry } from './B2B';
import { Collections, Performance } from './Collections';

const b = (v: string) => ({ '0-30': '0.0000', '31-45': '0.0000', '46-60': v, '61-90': '0.0000', '>90': '0.0000' });
const AGING = { as_of: '2026-11-25', outstanding: '2740.0000', ecl: '137.0000', udyam_unknown: true, buckets: b('2740.0000'),
  customers: [{ customer_id: 'c1', customer: 'Institution 0003', customer_code: 'C-003', outstanding: '2740.0000', overdue: '2740.0000',
    dso: '11.6', ecl: '137.0000', credit_limit: null, available_credit: null, msme_overdue: 0, buckets: b('2740.0000') }],
  invoices: [{ id: 'i1', doc_no: 'B2B/26-27/0007', doc_date: '2026-10-05', due_date: '2026-11-04', currency: 'INR', grand_total: '11800.0000',
    paid: '9050.0000', tds: '10.0000', charges: '50.0000', credited: '0.0000', customer: 'Institution 0003', customer_id: 'c1',
    outstanding: '2740.0000', outstanding_inr: '2740.0000', age_days: 51, bucket: '46-60', days_overdue: 21, msme_flag: null,
    expected_tds: '10.0000', fx_gain: '0.0000', realisation_due_date: null, realisation_overdue: false },
  { id: 'i2', doc_no: 'EXP/26-27/0001', doc_date: '2026-01-10', due_date: '2026-02-09', currency: 'USD', grand_total: '10000.0000',
    paid: '0.0000', tds: '0.0000', charges: '0.0000', credited: '0.0000', customer: 'Overseas 0031', customer_id: 'c2',
    outstanding: '10000.0000', outstanding_inr: '835000.0000', age_days: 319, bucket: '>90', days_overdue: 289, msme_flag: null,
    expected_tds: '0.0000', fx_gain: '0.0000', realisation_due_date: '2026-10-10', realisation_overdue: true }],
  receipts: [{ id: 'r1', receipt_date: '2026-10-20', mode: 'bank_transfer', bank_ref: 'SYNTH-UTR', amount_received: '9000.0000', currency: 'INR',
    fx_rate: '1.0000', tds_withheld: '10.0000', bank_charges: '50.0000', reversal_of: null, reason: null, customer: 'Institution 0003',
    reversed: false, allocated: '9060.0000' }] };
const POLICY = { items: [{ legal_entity_id: 'e-in', name: 'India', dso_window_days: 90, stock_deduction: false, revision: null,
  ecl_matrix: { '0-30': '0.005', '31-45': '0.01', '46-60': '0.05', '61-90': '0.10', '>90': '0.25' } }] };
const PERF = { from: '2026-04-01', to: '2026-12-15', items: [{ key: 'sp1', label: 'Salesperson 01', invoices: 4, net_sales: '100000.0000',
  cogs: '52000.0000', free_goods: '1120.0000', freight_borne: '1800.0000', schemes: '0.0000', commission: '2000.0000',
  commission_basis: 'invoiced', collected: '20000.0000', bank_charges: '0.0000', contribution: '43080.0000', margin: '0.4308', realisation: '0.9500' }],
  rules: [{ id: 'r1', salesperson: 'Salesperson 01', basis: 'invoiced', rate: '0.020000', valid_from: '2026-04-01' }] };
const LOOKUPS = { user_id: 'u1', entities: [{ id: 'e-in', name: 'India', country: 'IN', state_code: '33', b2b_store_id: 's1' }], states: [],
  territories: [], salespeople: [{ id: 'sp1', legal_entity_id: 'e-in', code: 'SP-01', display_name: 'Salesperson 01' }], warehouses: [{ id: 'w1', code: 'WH-IN-FACTORY', name: 'F' }],
  variants: [{ id: 'v1', sku: 'SKU-GF-17L', title: 'Filter' }], series: [] };
const CUSTOMERS = { unmasked: true, items: [{ id: 'c1', legal_name: 'Institution 0003', customer_code: 'C-003', status: 'active', state_code: '27', place_of_supply_default: '27' }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/receivables') ? AGING : u.includes('/b2b/policy') ? POLICY : u.includes('/b2b/performance') ? PERF
    : u.includes('/b2b/lookups') ? LOOKUPS : u.includes('/b2b/customers') ? CUSTOMERS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-110 / REQ-111 collections (SCR-125)', () => {
  it('shows aging, unknown MSME status and unrealised exports, and records a receipt against one invoice', async () => {
    const { container } = render(<Collections {...props} />);
    await screen.findByRole('rowheader', { name: /B2B\/26-27\/0007/ });
    expect(screen.getByText(/Udyam status is set/)).toBeDefined();
    expect(screen.getByText('Export not realised')).toBeDefined();
    expect(screen.queryByText('MSME 45-day')).toBeNull();  // unknown is never shown as a flag
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c1' } });
    fireEvent.change(screen.getByLabelText('Date'), { target: { value: '2026-11-26' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Amount received' }), { target: { value: '2740' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Apply to' }), { target: { value: 'i1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record receipt' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ customer_id: 'c1', amount_received: '2740', currency: 'INR', fx_rate: '1',
      allocations: [{ invoice_id: 'i1', amount: '2740', tds: '0', bank_charges: '0' }] });
    await noViolations(container);
  });

  it('saves the collection policy with string loss rates', async () => {
    render(<Collections {...props} />);
    fireEvent.click(await screen.findByRole('checkbox', { name: /Deduct stock/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save policy' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toEqual(['/api/v1/b2b/policy/e-in', { revision: null, dso_window_days: 90, stock_deduction: true,
      ecl_matrix: POLICY.items[0].ecl_matrix }]);
  });
});

describe('REQ-115 sales performance (SCR-127)', () => {
  it('shows contribution, commission basis and realisation, and adds a rule', async () => {
    const { container } = render(<Performance {...props} />);
    await screen.findAllByRole('rowheader', { name: 'Salesperson 01' });
    expect(screen.getByText('95.0%')).toBeDefined();
    expect(screen.getByText('2.00%')).toBeDefined();
    fireEvent.change(screen.getByRole('textbox', { name: 'Rate (0.02 = 2 %)' }), { target: { value: '0.025' } });
    fireEvent.change(screen.getByLabelText('Valid from'), { target: { value: '2026-12-01' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add rule' }));
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/b2b/commission-rules',
      { legal_entity_id: 'e-in', salesperson_id: null, basis: 'invoiced', rate: '0.025', valid_from: '2026-12-01' }]));
    await noViolations(container);
  });
});

describe('REQ-111 export invoice entry (SCR-123)', () => {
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
});
