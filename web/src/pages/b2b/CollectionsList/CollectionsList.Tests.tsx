import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Collections } from '.';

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
const CUSTOMERS = { unmasked: true, items: [{ id: 'c1', legal_name: 'Institution 0003', customer_code: 'C-003', status: 'active', state_code: '27', place_of_supply_default: '27' }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/receivables') ? AGING : u.includes('/b2b/policy') ? POLICY : u.includes('/b2b/customers') ? CUSTOMERS : {};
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
