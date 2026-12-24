import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Metrics } from '../../../services/profit';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { Chart } from '.';

const money = (amount: string) => ({ amount, currency: 'INR' });
const metrics = (over: Partial<Metrics> = {}): Metrics => ({
  sales: money('295308.9900'), net_sales: money('250262.0300'), ad_cost: money('10346.6700'), expenses: money('0.0000'),
  cogs: money('90000.0000'), gross_profit: money('117400.8900'), net_profit: money('116086.8900'),
  np_margin: '0.4639', gp_margin: '0.4691', roi: '1.2898', roas: '28.5414', poas: '11.2198',
  mer: '28.5414', tacos: '0.0350', aov: '12304.5413', asp: '12304.5413', pct_refunds: '0.0282', orders: 24, units: 71,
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

describe('Profit & loss (SCR-013) and Chart (SCR-012)', () => {
  it('charts sales bars and leaves a gap for a missing net profit', async () => {
    const { container } = withFilter(<Chart {...props} />);
    await screen.findByRole('img', { name: /Sales and net profit/ });
    expect(container.querySelectorAll('svg[role="img"] rect')).toHaveLength(2);
    expect(container.querySelector('polyline')!.getAttribute('points')!.split(' ')).toHaveLength(1);
    expect(screen.getAllByLabelText('unavailable').length).toBeGreaterThan(0);
  });
});
