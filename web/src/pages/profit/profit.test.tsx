import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { profitPath, type Metrics } from '../../profitApi';
import { DEFAULT_FILTER, FilterContext } from '../../shell/filters';
import { Chart } from './Chart';
import { multiple, percent, signedPercent } from './format';
import { Overview } from './Overview';
import { PnL } from './PnL';

const money = (amount: string) => ({ amount, currency: 'INR' });
const metrics = (over: Partial<Metrics> = {}): Metrics => ({
  sales: money('295308.9900'), net_sales: money('250262.0300'), ad_cost: money('10346.6700'), expenses: money('0.0000'),
  cogs: money('90000.0000'), gross_profit: money('117400.8900'), net_profit: money('116086.8900'),
  np_margin: '0.4639', gp_margin: '0.4691', roi: '1.2898', roas: '28.5414', poas: '11.2198',
  mer: '28.5414', tacos: '0.0350', aov: '12304.5413', pct_refunds: '0.0282', orders: 24, units: 71,
  returned_units: 2, flags: ['AD_SPEND_ESTIMATE'], status: 'fresh', ...over,
});
const envelope = { currency: 'INR', from: '2026-10-01', to: '2026-10-12', data_as_of: null, fx_rate_ids: [3, 4],
  stores: [{ id: 's1', name: 'Shopify India (SYNTH)', market: 'IN', currency: 'INR' }] };
const tile = (key: string) => ({ key, from: '2026-10-12', to: '2026-10-12', prior: null, metrics: metrics(),
  sales_vs_prior: { delta: money('1.0000'), pct: '1.4620' } });
const PAYLOADS: Record<string, unknown> = {
  summary: { ...envelope, metrics: metrics() },
  tiles: { ...envelope, today: '2026-10-12', tiles: ['today', 'yesterday', 'mtd', 'forecast', 'last_month'].map(tile) },
  products: { ...envelope, group_by: 'sku', items: [
    { key: 'v1', label: 'Gravity Filter · 17 L', sku: 'SKU-GF-17L', orders: 9, metrics: metrics() },
    { key: 'v2', label: 'Ceramic Candle · Twin Pack', sku: 'SKU-CANDLE-2', orders: 3,
      metrics: metrics({ cogs: null, gross_profit: null, net_profit: null, roi: null, flags: ['COGS_MISSING'], status: 'incomplete' }) },
  ] },
  pnl: { ...envelope, grain: 'month', basis: 'compat', columns: ['2026-09', '2026-10'], metrics: metrics(),
    rows: [{ line: 'sales', values: [money('100.0000'), money('200.0000')], total: money('300.0000') },
      { line: 'net_profit', values: [null, money('50.0000')], total: null }] },
};
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  void _init;
  const endpoint = String(url).split('/profit/')[1].split('?')[0];
  return new Response(JSON.stringify(PAYLOADS[endpoint]), { status: 200 });
});

beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function withFilter(node: React.ReactNode) {
  return render(<FilterContext.Provider value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>
    {node}</FilterContext.Provider>);
}
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined };

describe('profit formatting (presentation only)', () => {
  it('formats ratios with decimal arithmetic and keeps null explicit', () => {
    expect(percent('0.4639')).toBe('46.4%');
    expect(percent(null)).toBe('—');
    expect(multiple('28.5414')).toBe('28.54×');
    expect(signedPercent('1.4620')).toBe('+146.2%');
    expect(signedPercent('-0.0430')).toBe('-4.3%');
    expect(signedPercent(null)).toBe('Comparison unavailable');
  });

  it('builds endpoint queries from the shared filter', () => {
    const path = profitPath('pnl', { ...DEFAULT_FILTER, channel: 'shopify' }, { basis: 'cm' });
    expect(path).toBe('/profit/pnl?channel=shopify&period=mtd&basis=cm');
  });
});

describe('Business overview (SCR-120)', () => {
  it('renders server money strings, tiles and product rows; missing COGS is a dash with a flag', async () => {
    withFilter(<Overview {...props} />);
    await screen.findByText('Gravity Filter · 17 L');
    expect(screen.getAllByText('₹2,95,308.99').length).toBeGreaterThan(0);
    expect(screen.getAllByText('46.4%').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('region', { name: /profit metrics/ })).toHaveLength(5);
    expect(screen.getAllByText('+146.2%', { exact: false }).length).toBeGreaterThan(0);
    const candle = screen.getByText('Ceramic Candle · Twin Pack').closest('tr')!;
    expect(candle.textContent).toContain('—');
    expect(candle.textContent).toContain('COGS missing');
    const calls = fetchMock.mock.calls.map(([url]) => String(url));
    expect(calls.every(url => url.startsWith('/api/v1/profit/') || url.startsWith('/api/v1/targets/progress?'))).toBe(true); // SCR-131 MTD target rule
    expect(fetchMock.mock.calls[0][1]?.headers).toMatchObject({ 'X-Workspace-Id': 'ws-1' });
  });

  it('passes axe with live data in light and dark themes', async () => {
    for (const theme of ['light', 'dark']) {
      document.documentElement.dataset.theme = theme;
      const { container } = withFilter(<Overview {...props} />);
      await screen.findByText('Gravity Filter · 17 L');
      const results = await axe.run(container);
      expect(results.violations.map(v => `${v.id}: ${v.help}`), theme).toEqual([]);
      cleanup();
    }
    delete document.documentElement.dataset.theme;
  });

  it('preview mode makes no API calls', () => {
    withFilter(<Overview {...props} preview />);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText('Preview shows the layout only')).toBeDefined();
  });
});

describe('Profit & loss (SCR-013) and Chart (SCR-012)', () => {
  it('shows lines per column and re-requests the contribution view', async () => {
    withFilter(<PnL {...props} />);
    await screen.findByRole('rowheader', { name: 'Sales' });
    expect(screen.getByRole('columnheader', { name: '2026-10' })).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Contribution view' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes('basis=cm'))).toBe(true));
  });

  it('charts sales bars and leaves a gap for a missing net profit', async () => {
    const { container } = withFilter(<Chart {...props} />);
    await screen.findByRole('img', { name: /Sales and net profit/ });
    expect(container.querySelectorAll('rect.chart-bar')).toHaveLength(2);
    expect(container.querySelector('polyline')!.getAttribute('points')!.split(' ')).toHaveLength(1);
    expect(screen.getAllByLabelText('unavailable').length).toBeGreaterThan(0);
  });
});
