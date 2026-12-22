import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PnL } from '../../../pages/profit/PnL';
import { DEFAULT_FILTER, type ReportFilter } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { LineageButton, LineageContext } from './LineageDrawer.Component';
import type { Explain } from './LineageDrawer.Types';

const money = (amount: string) => ({ amount, currency: 'INR' });
const explain = (metric: string, over: Partial<Explain> = {}): Explain => ({
  metric, label: metric === 'net_profit' ? 'Net profit' : 'Sales', basis: 'compat', kind: 'money',
  value: money('116086.8900'), ratio: null, count: null, currency: 'INR', from: '2026-12-01', to: '2026-12-15',
  calc: { id: 'CALC-007', name: 'Net profit', formula: 'net_profit = sales + fees + cogs + advertising', golden_vectors: ['GV-074'] },
  note: 'Costs are negative.', flags: [], status: 'fresh',
  inputs: [{ metric: 'sales', label: 'Sales', value: money('295308.9900'), calc_id: 'CALC-001', flags: [], estimated: false },
    { metric: 'shipping_costs', label: 'Shipping costs', value: money('-1200.0000'), calc_id: 'CALC-105', flags: ['ESTIMATE'], estimated: true }],
  reconciliation: { np_compat: money('116086.8900'), np_cm: money('116086.8900'), equal: true },
  sources: { orders: 24, order_lines: 31, refunds: 2, fee_events: 40, ad_spend_days: 15, b2b_lines: 0,
    sample: [{ kind: 'order', ref: 'SYNTH-IN-0001', day: '2026-12-02' }] },
  fx_rate_ids: [], data_as_of: '2026-12-15T00:00:00+05:30', ...over,
});

let explainOver: Partial<Explain> = {};
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  void _init;
  const path = String(url);
  if (path.startsWith('/api/v1/explain/')) {
    const metric = path.split('/explain/')[1].split('?')[0];
    return new Response(JSON.stringify(explain(metric, explainOver)), { status: 200 });
  }
  if (path.startsWith('/api/v1/profit/pnl')) {
    const metrics = { sales: null, net_sales: null, ad_cost: null, expenses: null, cogs: null, gross_profit: null,
      net_profit: null, np_margin: null, gp_margin: null, roi: null, roas: null, poas: null, mer: null, tacos: null,
      aov: null, asp: null, pct_refunds: null, orders: 1, units: 1, returned_units: 0, flags: [], status: 'fresh' };
    return new Response(JSON.stringify({ currency: 'INR', from: '2026-12-01', to: '2026-12-15', data_as_of: null,
      fx_rate_ids: [], stores: [], grain: 'month', basis: 'compat', columns: ['2026-12'], metrics, compare: null,
      rows: [{ line: 'net_profit', values: [money('50.0000')], total: money('50.0000') }] }), { status: 200 });
  }
  return new Response('{}', { status: 404 });
});

beforeEach(() => {
  explainOver = {}; fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const session = { workspace: 'ws-1', preview: false, onSessionExpired: vi.fn() };
function wrap(node: React.ReactNode, filter: ReportFilter = DEFAULT_FILTER) {
  return <FilterContext.Provider value={{ filter, setFilter: () => undefined }}>
    <LineageContext.Provider value={session}>{node}</LineageContext.Provider></FilterContext.Provider>;
}
const urls = (prefix: string) => fetchMock.mock.calls.map(([u]) => String(u)).filter(u => u.startsWith(prefix));

describe('REQ-081', () => {
  describe('SCR-129 lineage drawer', () => {
    it('opens from a LineageButton with metric, filters and basis; shows definition, inputs and reconciliation', async () => {
      render(wrap(<LineageButton metric="net_profit" label="Net profit" basis="cm" />, { ...DEFAULT_FILTER, store: 's1' }));
      fireEvent.click(screen.getByRole('button', { name: 'How is Net profit calculated?' }));
      const dialog = await screen.findByRole('dialog', { name: 'Net profit' });
      await within(dialog).findByText('CALC-007');
      expect(urls('/api/v1/explain/')).toEqual(['/api/v1/explain/net_profit?store=s1&period=mtd&basis=cm']);
      expect(within(dialog).getByText('net_profit = sales + fees + cogs + advertising').tagName).toBe('CODE');
      expect(within(dialog).getByText('Golden vectors: GV-074')).toBeDefined();
      expect(within(dialog).getByText('Both views equal ✓')).toBeDefined();
      expect(within(dialog).getByText('est.')).toBeDefined();
      expect(within(dialog).getByText('Estimated')).toBeDefined();
      expect(within(dialog).getByText('SYNTH-IN-0001')).toBeDefined();
    });

    it('stacks an input level with a breadcrumb and Esc returns to level 1, then closes', async () => {
      render(wrap(<LineageButton metric="net_profit" label="Net profit" />));
      const invoker = screen.getByRole('button', { name: 'How is Net profit calculated?' });
      fireEvent.click(invoker);
      const dialog = await screen.findByRole('dialog');
      await within(dialog).findByText('CALC-007');
      fireEvent.click(within(dialog).getByRole('button', { name: 'How is Sales calculated?' }));
      const crumbs = await within(dialog).findByRole('navigation', { name: 'Lineage levels' });
      expect(within(crumbs).getByRole('button', { name: 'Net profit' })).toBeDefined();
      await waitFor(() => expect(urls('/api/v1/explain/').at(-1)).toContain('/explain/sales?'));
      await within(dialog).findByRole('heading', { level: 2, name: 'Sales' });
      fireEvent.keyDown(dialog, { key: 'Escape' });
      expect(within(dialog).queryByRole('navigation', { name: 'Lineage levels' })).toBeNull();
      await within(dialog).findByRole('heading', { level: 2, name: 'Net profit' });
      fireEvent.keyDown(dialog, { key: 'Escape' });
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(document.activeElement).toBe(invoker);
    });

    it('shows "—" for a null value, never 0, and passes axe', async () => {
      explainOver = { value: null, reconciliation: { np_compat: null, np_cm: null, equal: null } };
      render(wrap(<LineageButton metric="net_profit" label="Net profit" />));
      fireEvent.click(screen.getByRole('button', { name: 'How is Net profit calculated?' }));
      const dialog = await screen.findByRole('dialog');
      await within(dialog).findByText('CALC-007');
      expect(dialog.querySelector('[data-lineage-value]')!.textContent).toBe('—');
      expect(within(dialog).queryByText('Reconciliation')).toBeNull();
      expect((await axe.run(dialog)).violations.map(v => v.id)).toEqual([]);
    });

    it('copies a plain-text explanation when the clipboard is available', async () => {
      const writeText = vi.fn(async () => undefined);
      Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
      render(wrap(<LineageButton metric="net_profit" label="Net profit" />));
      fireEvent.click(screen.getByRole('button', { name: 'How is Net profit calculated?' }));
      const dialog = await screen.findByRole('dialog');
      await within(dialog).findByText('CALC-007');
      await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'Copy explanation' })); });
      expect(writeText).toHaveBeenCalledWith(expect.stringContaining('CALC-007 Net profit: net_profit ='));
      expect(within(dialog).getByText('Explanation copied')).toBeDefined();
    });

    it('P&L row labels carry a lineage button for the selected basis', async () => {
      render(wrap(<PnL {...session} />));
      fireEvent.click(await screen.findByRole('button', { name: 'How is Net profit calculated?' }));
      await screen.findByRole('dialog');
      expect(urls('/api/v1/explain/')[0]).toBe('/api/v1/explain/net_profit?period=mtd&basis=compat');
    });
  });
});
