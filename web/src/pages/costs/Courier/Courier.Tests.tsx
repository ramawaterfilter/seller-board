import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CourierActuals } from '.';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response('{}', { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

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
    render(<CourierActuals {...base} readOnly={false} stores={STORES} />);
    expect(await screen.findByText(/switched off until the provider file layouts are/)).toBeDefined();
    expect(screen.queryByRole('form', { name: 'Import courier invoice' })).toBeNull();
  });

  it('imports a CSV as text, reports held invoices and matches by order reference', async () => {
    mock(true);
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
