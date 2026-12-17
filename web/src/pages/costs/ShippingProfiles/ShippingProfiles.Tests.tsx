import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { parseSurcharges, ShippingProfiles } from '.';
import { withDirectory } from '../../../test/withDirectory';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const PRODUCTS = { items: [{ variant_id: 'v1', sku: 'SKU-CANDLE-2', title: 'Ceramic Candle · Twin Pack' }] };
const STORES = { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', active: true }] };

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({}), { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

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
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const path = String(url);
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      const body = path.includes('/fulfilment-profiles') ? PROFILES
        : path.includes('/return-cost-profiles') ? { items: [] } : path.includes('/stores') ? STORES : PRODUCTS;
      return new Response(JSON.stringify(body), { status: 200 });
    });
  });

  it('lists profiles, adds a pick & pack profile and changes the mixed-order policy', async () => {
    const { container } = render(<ShippingProfiles {...base} readOnly={false} />, { wrapper: withDirectory('INR') });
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

  it('is read only in a demo workspace', async () => {
    render(<ShippingProfiles {...base} readOnly />);
    await screen.findByRole('rowheader', { name: 'SYNTH courier' });
    expect(screen.queryByRole('form', { name: 'Add profile' })).toBeNull();
    expect((screen.getByLabelText('Mixed-order shipping for Shopify India (SYNTH)') as HTMLSelectElement).disabled).toBe(true);
  });
});

describe('Order rules and return costs (SCR-136 / SCR-033, REQ-090, REQ-091)', () => {
  const RETURNS = { items: [{ id: 'rp1', store_id: null, name: 'SYNTH returns desk', return_ship_per_item: inr('70.0000'),
    proc_per_package: inr('20.0000'), proc_per_item: inr('5.0000'), starts_on: '2026-01-01', ends_on: null, revision: 1,
    surcharges: [{ country: 'DE', amount: inr('150.0000') }] }] };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const path = String(url);
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      const body = path.includes('/return-cost-profiles') ? RETURNS
        : path.includes('/fulfilment-profiles') ? { items: [], stores: [] } : path.includes('/stores') ? STORES : PRODUCTS;
      return new Response(JSON.stringify(body), { status: 200 });
    });
  });

  it('posts a return cost profile with parsed country surcharges', async () => {
    expect(parseSurcharges(' DE 150, FR 90.5 ')).toEqual([{ country: 'DE', amount: '150' }, { country: 'FR', amount: '90.5' }]);
    const { container } = render(<ShippingProfiles {...base} readOnly={false} />, { wrapper: withDirectory('INR') });
    await screen.findByRole('rowheader', { name: 'SYNTH returns desk' });
    const form = screen.getByRole('form', { name: 'Add return cost profile' });
    // Field molecule: the label is wired to its control by id (no wrapping <label><span>).
    const field = (label: string) => within(form).getByLabelText(label);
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
