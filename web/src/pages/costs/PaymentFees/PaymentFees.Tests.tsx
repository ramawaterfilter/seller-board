import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PaymentFees } from '.';
import { withDirectory } from '../../../test/withDirectory';

const inr = (amount: string) => ({ amount, currency: 'INR' });

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({}), { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

describe('Shipping & payment-fee profiles (SCR-033 / SCR-135, REQ-033, REQ-034, REQ-035)', () => {
  const RULES = { items: [
    { id: 'r1', store_id: null, payment_method: 'cod', gateway: null, name: 'SYNTH COD remittance', mode: 'rule',
      platform_pct: '0.000000',
      gateway_pct: '0.025000', fixed_fee: inr('10.0000'), starts_on: '2026-01-01', ends_on: null, revision: 3 },
  ] };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const path = String(url);
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      const body = path.includes('/payment-fee-rules') ? RULES
        : { stores: [{ id: 'uk', name: 'Shopify UK (SYNTH)', active: true }, { id: 'in', name: 'Shopify India (SYNTH)', active: true }] };
      return new Response(JSON.stringify(body), { status: 200 });
    });
  });

  it('defaults the fixed-fee currency to the chosen store: GBP store -> GBP, INR store -> INR', async () => {
    render(<PaymentFees {...base} readOnly={false} />, { wrapper: withDirectory('INR', [{ id: 'uk', name: 'Shopify UK (SYNTH)', currency: 'GBP' }, { id: 'in', name: 'Shopify India (SYNTH)', currency: 'INR' }]) });
    await screen.findByRole('option', { name: 'Shopify UK (SYNTH)' });
    const currency = () => screen.getByLabelText<HTMLSelectElement>('Currency').value;
    fireEvent.change(screen.getByLabelText('Store'), { target: { value: 'uk' } });
    expect(currency()).toBe('GBP');
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH UK gateway' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-01-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add payment-fee rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ store_id: 'uk', currency: 'GBP' });
    fireEvent.change(screen.getByLabelText('Store'), { target: { value: 'in' } });
    expect(currency()).toBe('INR');
  });

  it('posts payment-fee percentages as fractions and deletes with the revision', async () => {
    const { container } = render(<PaymentFees {...base} readOnly={false} />, { wrapper: withDirectory('INR') });
    await screen.findByRole('rowheader', { name: 'SYNTH COD remittance' });
    expect(screen.getByText('2.50%')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH gateway' } });
    fireEvent.change(screen.getByLabelText('Gateway fee (%)'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Fixed fee per order'), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-01-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add payment-fee rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ payment_method: 'any', mode: 'rule', gateway: null,
      platform_pct: '0', gateway_pct: '0.02', fixed_fee: '3', currency: 'INR', store_id: null });
    fireEvent.click(screen.getByRole('button', { name: 'Delete SYNTH COD remittance' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/payment-fee-rules/r1?revision=3');
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
