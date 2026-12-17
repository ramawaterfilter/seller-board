import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Expenses } from '.';
import { withDirectory } from '../../../test/withDirectory';

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response('{}', { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

describe('Expenses (SCR-030 / SCR-031)', () => {
  const EXPENSES = { items: [
    { id: 'e1', store_id: null, kind: 'variable', name: 'SYNTH agency fee', category: null, amount: null,
      frequency: null, calc_basis: 'pct_ad_spend', rate: '0.100000', show_under_advertising: true,
      starts_on: '2026-01-01', ends_on: null, revision: 2 },
  ] };
  const STORES = { stores: [{ id: 's1', name: 'Shopify UK (SYNTH)', market: 'UK', active: true }] };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      return new Response(JSON.stringify(String(url).includes('/stores') ? STORES : EXPENSES), { status: 200 });
    });
  });

  it('posts an indirect expense with string amount and frequency', async () => {
    render(<Expenses {...base} readOnly={false} kind="indirect" />, { wrapper: withDirectory('INR') });
    await screen.findByRole('rowheader', { name: /SYNTH agency fee/ });
    const form = screen.getByRole('form', { name: 'Add indirect expense' });
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH rent' } });
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '3100' } });
    fireEvent.change(screen.getByLabelText('Frequency'), { target: { value: 'monthly_amortized' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-10-01' } });
    fireEvent.submit(form);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({
      kind: 'indirect', name: 'SYNTH rent', category: null, store_id: null, starts_on: '2026-10-01',
      ends_on: null, amount: '3100', currency: 'INR', frequency: 'monthly_amortized' });
  });

  it('defaults the currency to the chosen store (GBP store -> GBP, INR store -> INR), else the reporting currency', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      return new Response(JSON.stringify(String(url).includes('/stores') ? { stores: [
        { id: 'uk', name: 'Shopify UK (SYNTH)', market: 'UK', active: true },
        { id: 'in', name: 'Shopify India (SYNTH)', market: 'IN', active: true }] } : EXPENSES), { status: 200 });
    });
    render(<Expenses {...base} readOnly={false} kind="indirect" />, { wrapper: withDirectory('USD', [{ id: 'uk', name: 'Shopify UK (SYNTH)', currency: 'GBP' }, { id: 'in', name: 'Shopify India (SYNTH)', currency: 'INR' }]) });
    await screen.findByRole('option', { name: 'Shopify UK (SYNTH)' });
    const currency = () => screen.getByLabelText<HTMLSelectElement>('Currency').value;
    expect(currency()).toBe('USD');
    fireEvent.change(screen.getByLabelText('Applies to'), { target: { value: 'uk' } });
    expect(currency()).toBe('GBP');
    fireEvent.change(screen.getByLabelText('Applies to'), { target: { value: 'in' } });
    expect(currency()).toBe('INR');
    fireEvent.change(screen.getByLabelText('Applies to'), { target: { value: 'uk' } });
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH UK rent' } });
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '900' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-10-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add indirect expense' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({ store_id: 'uk', amount: '900', currency: 'GBP' });
  });

  it('converts a percentage rate to a fraction for variable rules and edits with the revision', async () => {
    const { container } = render(<Expenses {...base} readOnly={false} kind="variable" />);
    await screen.findByRole('rowheader', { name: /SYNTH agency fee/ });
    expect(screen.getByText('All stores (allocated by sales)', { selector: 'td' })).toBeDefined();
    expect(screen.getByText('Shown under advertising')).toBeDefined();
    expect(screen.getByText('10.00%')).toBeDefined();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'SYNTH commission' } });
    fireEvent.change(screen.getByLabelText('Rate (%)'), { target: { value: '2.5' } });
    fireEvent.change(screen.getByLabelText('Starts on'), { target: { value: '2026-01-01' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add variable expense rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toMatchObject({
      kind: 'variable', calc_basis: 'pct_of_sales', rate: '0.025', amount: null, currency: null });
    fireEvent.click(screen.getAllByRole('button').find(b => b.textContent === 'Edit SYNTH agency fee')!);
    fireEvent.submit(screen.getByRole('form', { name: 'Edit SYNTH agency fee' }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][1]?.method).toBe('PATCH');
    expect(JSON.parse(String(writes()[1][1]?.body))).toMatchObject({ revision: 2, rate: '0.1', show_under_advertising: true });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
