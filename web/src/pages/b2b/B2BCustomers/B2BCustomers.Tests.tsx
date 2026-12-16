import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Customers } from '.';

const LOOKUPS = { user_id: 'u-maker', entities: [{ id: 'e-in', name: 'Rama Pure Water India (SYNTH)', country: 'IN', state_code: '33', b2b_store_id: 's1' }],
  states: [{ code: '33', name: 'Tamil Nadu' }, { code: '29', name: 'Karnataka' }], territories: [{ id: 't1', legal_entity_id: 'e-in', code: 'SOUTH', name: 'South' }],
  salespeople: [], warehouses: [], variants: [], series: [] };
const CUSTOMERS = { unmasked: false, items: [{ id: 'c1', legal_entity_id: 'e-in', entity: 'India', customer_code: 'C-001', legal_name: 'Distributor 0001',
  customer_type: 'distributor', gst_registration_type: 'regular', gstin: '33•••••••••••ZQ', state_code: '33', place_of_supply_default: '33',
  credit_terms_days: 30, credit_limit: '50000.0000', territory: 'South', salesperson: null, posted_invoices: 1, billed_net: '21240.0000',
  last_invoice: '2026-10-05', status: 'active', revision: 1 }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/lookups') ? LOOKUPS : u.includes('/b2b/customers') ? CUSTOMERS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-106 B2B customers (SCR-122)', () => {
  it('lists masked GSTINs and adds a customer with the entity and state', async () => {
    const { container } = render(<Customers {...props} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    expect(screen.getByText('GSTIN and PAN masked (needs tax identifier access)')).toBeDefined();
    fireEvent.change(screen.getByRole('textbox', { name: 'Code' }), { target: { value: 'c-010' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Legal name' }), { target: { value: 'Dealer 0010' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'GST registration' }), { target: { value: 'unregistered' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add customer' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ legal_entity_id: 'e-in', customer_code: 'C-010', gstin: null, gst_registration_type: 'unregistered' });
    await noViolations(container);
  });

  it('shows a read-only notice and no forms without the maker role', async () => {
    render(<Customers {...props} canWrite={false} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    expect(screen.getByText(/Read only here/)).toBeDefined();
    expect(screen.queryByRole('button', { name: 'Add customer' })).toBeNull();
  });
});
