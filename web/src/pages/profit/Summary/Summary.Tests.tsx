import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Metrics } from '../../../services/profit';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { DirectoryContext } from '../../../hooks/useWorkspaceDirectory';
import { SummaryDashboard } from '.';

/* SCR-003 summary dashboard (F-A05, REQ-005). Synthetic stores and amounts only. */
const inr = (amount: string) => ({ amount, currency: 'INR' });
const metrics = (net: string | null, over: Partial<Metrics> = {}): Metrics => ({
  sales: inr('1000.0000'), net_sales: inr('900.0000'), ad_cost: inr('100.0000'), expenses: inr('0.0000'),
  cogs: inr('300.0000'), gross_profit: inr('500.0000'), net_profit: net === null ? null : inr(net),
  np_margin: null, gp_margin: null, roi: null, roas: null, poas: null, mer: null, tacos: null, aov: null, asp: null,
  pct_refunds: null, orders: 7, units: 9, returned_units: 0, flags: [], status: 'fresh', ...over,
});
const FRESH = new Date().toISOString();
const STORES = [
  { id: 'in-1', name: 'Shopify India SYNTH', channel: 'shopify', market: 'IN', currency: 'INR', active: true, legal_entity_id: 'e1' },
  { id: 'uk-1', name: 'Amazon UK SYNTH', channel: 'amazon', market: 'UK', currency: 'GBP', active: true, legal_entity_id: 'e1' },
  { id: 'b2b-1', name: 'B2B SYNTH', channel: 'b2b', market: 'IN', currency: 'INR', active: true, legal_entity_id: 'e1' },
  { id: 'old', name: 'Retired SYNTH', channel: 'shopify', market: 'IN', currency: 'INR', active: false, legal_entity_id: 'e1' },
];
// Float would see the first two as equal (both 1e14 as doubles); decimal ordering puts uk-1 first.
const NET: Record<string, string | null> = {
  'in-1': '99999999999999.9998', 'uk-1': '99999999999999.9999', 'b2b-1': null, total: '5.0000',
};
let asOf: Record<string, string | null> = {};

const pnl = (key: string) => ({
  currency: 'INR', from: '2026-12-01', to: '2026-12-15', data_as_of: asOf[key] ?? null, fx_rate_ids: [],
  stores: [], grain: 'month', basis: 'compat', compare: { mode: 'previous', from: '2026-11-01', to: '2026-11-15' },
  columns: ['2026-11', '2026-12'],
  rows: [
    { line: 'sales', values: [inr('400.0000'), inr('600.0000')], total: inr('1000.0000'), delta_pct: '0.2500' },
    { line: 'advertising', values: [inr('-40.0000'), inr('-60.0000')], total: inr('-100.0000'), delta_pct: '-0.5000' },
    { line: 'cogs', values: [null, null], total: key === 'b2b-1' ? null : inr('-300.0000'), delta_pct: null },
    { line: 'net_profit', values: [inr('1.0000'), inr('2.0000')], total: NET[key] ? inr(NET[key]!) : null, delta_pct: null },
  ],
  metrics: metrics(NET[key], key === 'b2b-1' ? { flags: ['COGS_MISSING'], status: 'incomplete' } : {}),
});
const gbp = (amount: string) => ({ amount, currency: 'GBP' });
const sourceSummary = {
  currency: 'GBP', from: '2026-12-01', to: '2026-12-15', data_as_of: null, fx_rate_ids: [1], stores: [],
  metrics: { ...metrics('11.0000'), sales: gbp('1175.7100'), ad_cost: gbp('1.0000'), gross_profit: gbp('5.0000'), net_profit: gbp('3.0000') },
};

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  void _init;
  const u = new URL(String(url), 'http://x');
  if (u.pathname.endsWith('/stores')) return new Response(JSON.stringify({ stores: STORES }), { status: 200 });
  const store = u.searchParams.get('store') ?? 'total';
  if (u.pathname.endsWith('/profit/summary')) {
    expect(u.searchParams.get('currency')).toBe('GBP');
    return new Response(JSON.stringify(sourceSummary), { status: 200 });
  }
  expect(u.searchParams.get('compare')).toBe('previous');
  return new Response(JSON.stringify(pnl(store)), { status: 200 });
});

beforeEach(() => { asOf = { 'in-1': FRESH, 'uk-1': FRESH }; fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const onOpenStore = vi.fn();
function renderSummary() {
  // the shell provides its active stores (the dashboard no longer fetches /stores itself)
  const directory = { reportingCurrency: 'GBP', demo: false, stores: STORES.filter(s => s.active), entities: [] };
  return render(<DirectoryContext.Provider value={directory}>
    <FilterContext.Provider value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>
      <SummaryDashboard workspace="ws-1" preview={false} onSessionExpired={() => undefined} onOpenStore={onOpenStore} />
    </FilterContext.Provider></DirectoryContext.Provider>);
}
const groups = () => screen.getAllByRole('region').filter(r => r.hasAttribute('data-metric-tile'));

describe('REQ-005', () => {
  it('renders a tile group per active account plus Total, with server money and prior %', async () => {
    renderSummary();
    await screen.findByRole('heading', { name: 'Total' });
    expect(groups().map(g => g.getAttribute('aria-labelledby'))).toHaveLength(4);
    expect(screen.queryByText('Retired SYNTH')).toBeNull();
    const total = screen.getByRole('region', { name: 'Total' });
    expect(within(total).getAllByText('₹1,000.00').length).toBeGreaterThan(0);
    expect(within(total).getByText('₹5.00')).toBeDefined();
    expect(within(total).getByText('+25.0% vs prior')).toBeDefined();
    // Advertising ratio reads as spend change: compat line -0.5 becomes +50 %.
    expect(within(total).getByText('+50.0% vs prior')).toBeDefined();
    expect(within(total).getAllByText('— vs prior').length).toBeGreaterThan(0);
    const b2b = screen.getByRole('region', { name: 'B2B SYNTH' });
    expect(within(b2b).getByText('COGS missing')).toBeDefined();
    expect(within(b2b).getByLabelText('unavailable')).toBeDefined();
  });

  it('shows the source-currency amount for a GBP store without computing a rate', async () => {
    renderSummary();
    const uk = await screen.findByRole('region', { name: 'Amazon UK SYNTH' });
    expect(within(uk).getByText('£1,175.71')).toBeDefined();
    expect(within(uk).getByText(/converted to INR at the manual dated rate/i)).toBeDefined();
    const describedBy = within(uk).getAllByText('₹1,000.00')[0].closest('strong')!.getAttribute('aria-describedby')!;
    expect(document.getElementById(describedBy)!.textContent).toContain('£1,175.71 in GBP');
    const india = screen.getByRole('region', { name: 'Shopify India SYNTH' });
    expect(within(india).queryByText(/in GBP/)).toBeNull();
  });

  it('orders accounts by net profit with decimal comparison (float would tie)', async () => {
    expect(Number(NET['in-1'])).toBe(Number(NET['uk-1']));
    renderSummary();
    await screen.findByRole('heading', { name: 'Total' });
    expect(groups().map(g => within(g).getByRole('heading').textContent))
      .toEqual(['Total', 'Amazon UK SYNTH', 'Shopify India SYNTH', 'B2B SYNTH']);
  });

  it('opens the dashboard filtered to a store', async () => {
    renderSummary();
    fireEvent.click(await screen.findByRole('button', { name: 'Open dashboard: Amazon UK SYNTH' }));
    expect(onOpenStore).toHaveBeenCalledWith('uk-1');
  });

  it('P&L view: accounts + Total columns, null as a dash; account multi-select hides a column', async () => {
    renderSummary();
    fireEvent.click(await screen.findByRole('tab', { name: 'P&L' }));
    expect(screen.getByRole('tab', { name: 'P&L', selected: true })).toBeDefined();
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('columnheader').map(h => h.textContent))
      .toEqual(['P&L line (INR)', 'Amazon UK SYNTH', 'Shopify India SYNTH', 'B2B SYNTH', 'Total']);
    const cogs = within(table).getByRole('row', { name: /Cost of goods/ });
    expect(within(cogs).getByLabelText('unavailable')).toBeDefined();
    fireEvent.click(screen.getByRole('checkbox', { name: 'B2B SYNTH' }));
    expect(within(screen.getByRole('table')).queryByText('B2B SYNTH')).toBeNull();
    expect(screen.getByText(/Total covers all 3 accounts/)).toBeDefined();
  });

  it('Chart view lists monthly net profit per account', async () => {
    renderSummary();
    fireEvent.click(await screen.findByRole('tab', { name: 'Chart' }));
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('rowheader').map(h => h.textContent)).toEqual(['2026-11', '2026-12']);
    expect(within(table).getAllByText('₹2.00')).toHaveLength(3);
    fireEvent.click(screen.getByRole('tab', { name: 'Tiles' }));
    expect(screen.getByRole('heading', { name: 'Total' })).toBeDefined();
  });

  it('flags stale data older than 24 h', async () => {
    asOf = { 'in-1': FRESH, 'uk-1': '2026-01-01T00:00:00+00:00' };
    renderSummary();
    expect(await screen.findByText('Stale data')).toBeDefined();
    expect(screen.getByText(/Last sync over 24 h ago: Amazon UK SYNTH/)).toBeDefined();
  });

  it('is fresh when every sync is recent', async () => {
    renderSummary();
    expect(await screen.findByText('Synced within 24 h')).toBeDefined();
  });

  it('preview shows the layout-only empty state', () => {
    render(<SummaryDashboard workspace="" preview onSessionExpired={() => undefined} onOpenStore={onOpenStore} />);
    expect(screen.getByText('Preview shows the layout only')).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  for (const view of ['Tiles', 'Chart', 'P&L']) {
    it(`passes axe (${view})`, async () => {
      const { container } = renderSummary();
      fireEvent.click(await screen.findByRole('tab', { name: view }));
      const results = await axe.run(container);
      expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
    });
  }
});
