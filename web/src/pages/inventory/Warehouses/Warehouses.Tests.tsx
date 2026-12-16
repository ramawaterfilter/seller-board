import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Warehouses } from './Warehouses.Layout';

const reply = {
  warehouses: [{ id: 'w1', code: 'WH-UK', name: 'SYNTH UK warehouse', kind: 'store', stock_source: null, counts_from: 'shopify', revision: 3, locations: ['SYNTH Shop'] }],
  locations: [
    { source: 'shopify_location', location: 'SYNTH Prep', mapped: false, warehouse_id: null, revision: null },
    { source: '3pl_file', location: 'SYNTH Bay', mapped: true, warehouse_id: null, revision: 2 },
  ],
};
const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => new Response(JSON.stringify(init?.method && init.method !== 'GET' ? {} : reply), { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'c', preview: false, readOnly: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), i?.method, JSON.parse(String(i?.body ?? '{}'))]);

describe('REQ-056 warehouses and location mapping (WP-15, CALC-092)', () => {
  it('maps a seen location, marks not stock, pins a source and adds a warehouse', async () => {
    const { container } = render(<Warehouses {...props} />);
    await screen.findByText('1 location not mapped. Their stock is not counted until you choose a warehouse or mark them not stock.');
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse for SYNTH Prep' }), { target: { value: 'w1' } });
    await waitFor(() => expect(writes()).toContainEqual([expect.stringContaining('/inventory/locations'), 'PUT',
      { source: 'shopify_location', location: 'SYNTH Prep', warehouse_id: 'w1', revision: null }]));
    fireEvent.change(screen.getByRole('combobox', { name: 'Stock source for SYNTH UK warehouse' }), { target: { value: 'feed' } });
    await waitFor(() => expect(writes()).toContainEqual([expect.stringContaining('/inventory/warehouses/w1'), 'PATCH', { revision: 3, stock_source: 'feed' }]));
    expect(screen.getByText('Not stock')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Code' }), { target: { value: 'wh-3pl' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), { target: { value: 'SYNTH 3PL' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add warehouse' }));
    await waitFor(() => expect(writes()).toContainEqual([expect.stringContaining('/inventory/warehouses'), 'POST', { code: 'WH-3PL', name: 'SYNTH 3PL', kind: '3pl' }]));
    await clean(container);
  });

  it('is read only for demo workspaces', async () => {
    render(<Warehouses {...props} readOnly />);
    await screen.findByText('SYNTH Prep');
    expect(screen.queryByRole('button', { name: 'Add warehouse' })).toBeNull();
    expect((screen.getByRole('combobox', { name: 'Warehouse for SYNTH Prep' }) as HTMLSelectElement).disabled).toBe(true);
  });
});

async function clean(el: Element) { expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]); }
