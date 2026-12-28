import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Performance } from '.';

const PERF = { from: '2026-04-01', to: '2026-12-15', currency: 'INR', items: [{ key: 'sp1', label: 'Salesperson 01', currency: 'INR', invoices: 4, net_sales: '100000.0000',
  cogs: '52000.0000', free_goods: '1120.0000', freight_borne: '1800.0000', schemes: '0.0000', commission: '2000.0000',
  commission_basis: 'invoiced', collected: '20000.0000', bank_charges: '0.0000', contribution: '43080.0000', margin: '0.4308', realisation: '0.9500' }],
  rules: [{ id: 'r1', salesperson: 'Salesperson 01', basis: 'invoiced', rate: '0.020000', valid_from: '2026-04-01' }] };
const LOOKUPS = { user_id: 'u1', entities: [{ id: 'e-in', name: 'India', country: 'IN', state_code: '33', b2b_store_id: 's1' }], states: [],
  territories: [], salespeople: [{ id: 'sp1', legal_entity_id: 'e-in', code: 'SP-01', display_name: 'Salesperson 01' }], warehouses: [], variants: [], series: [] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/performance') ? PERF : u.includes('/b2b/lookups') ? LOOKUPS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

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
