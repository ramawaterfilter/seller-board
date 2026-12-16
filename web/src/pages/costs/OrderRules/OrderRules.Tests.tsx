import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { OrderRules } from '.';

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({}), { status: 200 }));
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = { workspace: 'ws-1', csrf: 'csrf-1', preview: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET');

describe('Order rules and return costs (SCR-136 / SCR-033, REQ-090, REQ-091)', () => {
  const RULES = {
    items: [{ id: 'x1', store_id: null, rule_type: 'tag', value: 'RTO', retain_costs: true, treat_as_rto: true, revision: 2 },
      { id: 'x2', store_id: null, rule_type: 'status', value: 'cancelled', retain_costs: true, treat_as_rto: false, revision: 5 }],
    observed: { statuses: ['cancelled', 'fulfilled'], channels: ['online_store'], tags: ['COD_CANCELLED', 'RTO'] },
  };
  beforeEach(() => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const path = String(url);
      if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({}), { status: 200 });
      const body = path.includes('/order-inclusion-rules') ? RULES
        : { stores: [{ id: 's1', name: 'Shopify India (SYNTH)', active: true }] };
      return new Response(JSON.stringify(body), { status: 200 });
    });
  });

  it('adds a tag rule from observed values, toggles kept costs and keeps RTO costs locked', async () => {
    const { container } = render(<OrderRules {...base} readOnly={false} />);
    await screen.findByRole('rowheader', { name: 'cancelled' });
    expect(container.querySelectorAll('#observed-values option')).toHaveLength(2);  // tags
    fireEvent.change(screen.getByLabelText('Value'), { target: { value: 'COD_CANCELLED' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Add exclusion rule' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({ rule_type: 'tag', value: 'COD_CANCELLED', store_id: null,
      retain_costs: true, treat_as_rto: false });
    expect((screen.getByLabelText('Kept for RTO') as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('Kept for cancelled'));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1][0]).toContain('/order-inclusion-rules/x2');
    expect(JSON.parse(String(writes()[1][1]?.body))).toEqual({ revision: 5, retain_costs: false });
    const results = await axe.run(container);
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
