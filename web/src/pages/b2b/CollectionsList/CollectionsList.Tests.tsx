import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Collections } from '.';

const b = (v: string) => ({ '0-30': '0.0000', '31-45': '0.0000', '46-60': v, '61-90': '0.0000', '>90': '0.0000' });
const AGING = { as_of: '2026-11-25', outstanding: '2740.0000', ecl: '137.0000', udyam_unknown: true, buckets: b('2740.0000'), base_currency: 'INR',
  by_currency: { INR: { buckets: b('2740.0000'), outstanding: '2740.0000', ecl: '137.0000' }, GBP: { buckets: b('90.0000'), outstanding: '90.0000', ecl: '0.0000' } },
  customers: [{ customer_id: 'c1', customer: 'Institution 0003', customer_code: 'C-003', base_currency: 'INR', outstanding: '2740.0000', overdue: '2740.0000',
    dso: '11.6', ecl: '137.0000', credit_limit: null, available_credit: null, msme_overdue: 0, buckets: b('2740.0000') },
  { customer_id: 'c3', customer: 'SYNTH Dealer Ltd', customer_code: 'UK-D-001', base_currency: 'GBP', outstanding: '90.0000', overdue: '0.0000',
    dso: null, ecl: '0.0000', credit_limit: null, available_credit: null, msme_overdue: 0, buckets: b('90.0000') }],
  invoices: [{ id: 'i1', doc_no: 'B2B/26-27/0007', doc_date: '2026-10-05', due_date: '2026-11-04', currency: 'INR', grand_total: '11800.0000',
    paid: '9050.0000', tds: '10.0000', charges: '50.0000', credited: '0.0000', customer: 'Institution 0003', customer_id: 'c1',
    outstanding: '2740.0000', base_currency: 'INR', outstanding_base: '2740.0000', outstanding_inr: '2740.0000', age_days: 51, bucket: '46-60', days_overdue: 21, msme_flag: null,
    expected_tds: '10.0000', fx_gain: '0.0000', realisation_due_date: null, realisation_overdue: false },
  { id: 'i2', doc_no: 'EXP/26-27/0001', doc_date: '2026-01-10', due_date: '2026-02-09', currency: 'USD', grand_total: '10000.0000',
    paid: '0.0000', tds: '0.0000', charges: '0.0000', credited: '0.0000', customer: 'Overseas 0031', customer_id: 'c2',
    outstanding: '10000.0000', base_currency: 'INR', outstanding_base: '835000.0000', outstanding_inr: '835000.0000', age_days: 319, bucket: '>90', days_overdue: 289, msme_flag: null,
    expected_tds: '0.0000', fx_gain: '0.0000', realisation_due_date: '2026-10-10', realisation_overdue: true }],
  receipts: [{ id: 'r1', receipt_date: '2026-10-20', mode: 'bank_transfer', bank_ref: 'SYNTH-UTR', amount_received: '9000.0000', currency: 'INR',
    fx_rate: '1.0000', tds_withheld: '10.0000', bank_charges: '50.0000', reversal_of: null, reason: null, customer: 'Institution 0003',
    reversed: false, allocated: '9060.0000', tds_status: 'EXPECTED', tds_form: null, certificate_ref: null, certificate_date: null,
    customer_id: 'c1', tds_fy: '2026-27', tds_quarter: 3, quarter_certificate_no: null },
  { id: 'r2', receipt_date: '2026-10-02', mode: 'cheque', bank_ref: null, amount_received: '500.0000', currency: 'INR',
    fx_rate: '1.0000', tds_withheld: '5.0000', bank_charges: '0.0000', reversal_of: null, reason: null, customer: 'Institution 0003',
    reversed: false, allocated: '505.0000', tds_status: 'RECEIVED', tds_form: '16A', certificate_ref: 'SYNTHCERT01', certificate_date: '2027-01-15',
    customer_id: 'c1', tds_fy: '2026-27', tds_quarter: 3, quarter_certificate_no: null },
  { id: 'r3', receipt_date: '2026-07-02', mode: 'cheque', bank_ref: null, amount_received: '500.0000', currency: 'INR',
    fx_rate: '1.0000', tds_withheld: '4.0000', bank_charges: '0.0000', reversal_of: null, reason: null, customer: 'Institution 0003',
    reversed: false, allocated: '504.0000', tds_status: 'MISMATCH', tds_form: null, certificate_ref: null, certificate_date: null,
    customer_id: 'c1', tds_fy: '2026-27', tds_quarter: 2, quarter_certificate_no: 'SYNTH16A-Q2' }],
  tds_quarters: [{ customer_id: 'c1', customer: 'Institution 0003', customer_code: 'C-003', fy: '2026-27', quarter: 3, tds_withheld: '15.0000',
    receipts: 2, certificate_no: null, certificate_date: null, certificate_amount: null, difference: null, status: 'EXPECTED' },
  { customer_id: 'c1', customer: 'Institution 0003', customer_code: 'C-003', fy: '2026-27', quarter: 2, tds_withheld: '4.0000',
    receipts: 1, certificate_no: 'SYNTH16A-Q2', certificate_date: '2026-11-15', certificate_amount: '5.0000', difference: '1.0000', status: 'MISMATCH' }],
  tds: { expected: '10.0000', received: '9.0000' } };
const POLICY = { items: [{ legal_entity_id: 'e-in', name: 'India', dso_window_days: 90, stock_deduction: false, revision: null,
  ecl_matrix: { '0-30': '0.005', '31-45': '0.01', '46-60': '0.05', '61-90': '0.10', '>90': '0.25' } }] };
const CUSTOMERS = { unmasked: true, items: [{ id: 'c1', legal_name: 'Institution 0003', customer_code: 'C-003', status: 'active', state_code: '27', place_of_supply_default: '27', legal_entity_id: 'e-in', currency: 'INR' },
  { id: 'c3', legal_name: 'SYNTH Dealer Ltd', customer_code: 'UK-D-001', status: 'active', state_code: null, place_of_supply_default: null, legal_entity_id: 'e-gb', currency: 'GBP' },
  { id: 'c2', legal_name: 'Overseas 0031', customer_code: 'C-031', status: 'active', state_code: null, place_of_supply_default: null, legal_entity_id: 'e-in', currency: 'USD' }] };
const LOOKUPS = { entities: [{ id: 'e-in', tax_regime: 'GST_SELLER', b2b_currency: 'INR' }, { id: 'e-gb', tax_regime: 'VAT_SELLER', b2b_currency: 'GBP' }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/receivables') ? AGING : u.includes('/b2b/policy') ? POLICY : u.includes('/b2b/customers') ? CUSTOMERS : u.includes('/b2b/lookups') ? LOOKUPS : {};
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
    expect(writes()[0][1]).toMatchObject({ customer_id: 'c1', amount_received: '2740', currency: 'INR', tds_withheld: '0', bank_charges: '0',
      allocations: [{ invoice_id: 'i1', amount: '2740', tds: '0', bank_charges: '0' }] });
    expect(writes()[0][1]).not.toHaveProperty('fx_rate');  // same currency as the base: the server takes 1
    await noViolations(container);
  });

  it('never assumes a rate of 1 for a receipt in another currency than the entity base', async () => {
    render(<Collections {...props} />);
    await screen.findByRole('rowheader', { name: /B2B\/26-27\/0007/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c2' } });  // USD customer of the INR entity
    const rate = screen.getByRole('textbox', { name: 'Rate to INR' }) as HTMLInputElement;
    expect(rate.value).toBe('');
    expect(rate.required).toBe(true);
    fireEvent.change(rate, { target: { value: '83.5' } });
    fireEvent.change(screen.getByLabelText('Date'), { target: { value: '2026-11-26' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Amount received' }), { target: { value: '100' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'TDS withheld' }), { target: { value: '' } });  // cleared fields go as '0'
    fireEvent.click(screen.getByRole('button', { name: 'Record receipt' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ customer_id: 'c2', currency: 'USD', fx_rate: '83.5', tds_withheld: '0', bank_charges: '0' });
  });

  it('REQ-110 CC-002: aging and totals per entity base currency; a VAT customer receipt defaults to its currency with no rate', async () => {
    const { container } = render(<Collections {...props} />);
    await screen.findByRole('rowheader', { name: /B2B\/26-27\/0007/ });
    const aging = screen.getByRole('table', { name: 'Receivables aging by customer' });
    expect(within(aging).getByRole('rowheader', { name: 'Total (INR)' })).toBeDefined();
    const gb = within(aging).getByRole('rowheader', { name: 'Total (GBP)' }).closest('tr')!;
    expect(within(gb).getAllByText('£90.00')).toHaveLength(2);  // 46-60 bucket and outstanding
    expect(within(screen.getByRole('rowheader', { name: /SYNTH Dealer Ltd/ }).closest('tr')!).getAllByText('£90.00').length).toBeGreaterThan(0);
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c3' } });
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveProperty('value', 'GBP');
    expect(screen.queryByRole('textbox', { name: /^Rate to/ })).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'TDS withheld' })).toBeNull();  // s.194Q is Indian law
    fireEvent.change(screen.getByRole('combobox', { name: 'Currency' }), { target: { value: 'INR' } });
    expect(screen.getByRole('textbox', { name: 'Rate to GBP' })).toBeDefined();
    fireEvent.change(screen.getByRole('combobox', { name: 'Currency' }), { target: { value: 'GBP' } });
    fireEvent.change(screen.getByLabelText('Date'), { target: { value: '2026-11-26' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Amount received' }), { target: { value: '90' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record receipt' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ customer_id: 'c3', amount_received: '90', currency: 'GBP', tds_withheld: '0', allocations: [] });
    expect(writes()[0][1]).not.toHaveProperty('fx_rate');  // toggled INR and back: no '' is ever sent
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

  it('REQ-110 shows TDS by customer quarter with the difference, and records one certificate per quarter (F-M05)', async () => {
    const { container } = render(<Collections {...props} />);
    await screen.findByRole('rowheader', { name: /B2B\/26-27\/0007/ });
    expect(screen.getByText('Expected TDS outstanding')).toBeDefined();
    const quarters = screen.getByRole('table', { name: 'TDS certificates by customer and quarter' });
    expect(within(quarters).getByText('FY 2026-27 Q3')).toBeDefined();
    expect(within(quarters).getByText('TDS expected')).toBeDefined();
    expect(within(quarters).getByText('Certificate differs')).toBeDefined();
    expect(screen.getByText('Form 16A · SYNTHCERT01 · 2027-01-15')).toBeDefined();  // per-receipt reference recorded before the change
    expect(screen.getByText('2026-27 Q2 · SYNTH16A-Q2')).toBeDefined();
    fireEvent.change(screen.getByRole('combobox', { name: 'Deductor (customer)' }), { target: { value: 'c1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Financial year' }), { target: { value: '2026-27' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Quarter' }), { target: { value: '3' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Certificate number' }), { target: { value: 'SYNTH16A-Q3' } });
    fireEvent.change(screen.getByLabelText('Certificate date'), { target: { value: '2027-02-01' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'TDS amount on certificate (INR)' }), { target: { value: '15' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record certificate' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toEqual(['/api/v1/b2b/tds-certificates', { customer_id: 'c1', fy: '2026-27', quarter: 3,
      certificate_no: 'SYNTH16A-Q3', certificate_date: '2027-02-01', amount: '15' }]);
    await noViolations(container);
  });

  it('offers no certificate form to a viewer', async () => {
    render(<Collections {...props} canWrite={false} canApprove={false} />);
    await screen.findByRole('rowheader', { name: /B2B\/26-27\/0007/ });
    expect(screen.queryByRole('button', { name: 'Record certificate' })).toBeNull();
  });
});
