import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { Cashflow } from './Cashflow.Layout';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const CASH = { currency: 'INR', from: '2026-09-01', to: '2026-10-31', fx_missing: false, forecast_next_net: inr('1000.0000'),
  forecast_closing: inr('6000.0000'), rows: [
    { month: '2026-09', complete: true, opening: inr('0.0000'), payouts: inr('9000.0000'), investments: inr('0.0000'), expenses: inr('-3000.0000'),
      goods: inr('-2000.0000'), dividends: inr('0.0000'), net: inr('4000.0000'), closing: inr('4000.0000') },
    { month: '2026-10', complete: false, opening: inr('4000.0000'), payouts: null, investments: inr('0.0000'), expenses: inr('-1000.0000'),
      goods: inr('0.0000'), dividends: inr('0.0000'), net: null, closing: null }],
  entries: [{ id: 'x1', day: '2026-09-01', kind: 'opening', amount: inr('500.0000'), note: null, revision: 1 }] };
const routes: [string, unknown][] = [['/finance/cashflow?', CASH]];
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (u.includes('/export') && !u.endsWith('/exports') && (!init?.method || init.method === 'GET') && !u.includes('/exports?')) {
    return new Response('a,b\n1,2\n', { status: 200, headers: { 'content-disposition': 'attachment; filename="file.csv"' } });
  }
  const hit = routes.find(([p]) => u.includes(p) || `${u}?`.includes(p));
  if (init?.method === 'DELETE') return new Response(null, { status: 204 });
  return new Response(JSON.stringify(hit ? hit[1] : {}), { status: 200 });
});
beforeEach(() => {
  fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock);
  URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
});
import { withDirectory } from '../../../test/withDirectory';
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const withFilter = (node: React.ReactNode) => render(<FilterContext.Provider
  value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>{node}</FilterContext.Provider>, { wrapper: withDirectory('INR') });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', readOnly: false };
const calls = (method: string) => fetchMock.mock.calls.filter(([, i]) => (i?.method ?? 'GET') === method).map(([u, i]) => [String(u), i]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-153 Cashflow (SCR-112, CALC-073)', () => {
  it('shows months with unknown as a dash, the forecast, and adds an entry', async () => {
    const { container } = withFilter(<Cashflow {...props} />);
    await screen.findByRole('rowheader', { name: /2026-10/ });
    expect(screen.getByText('in progress')).toBeDefined();
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText('Date'), { target: { value: '2026-10-01' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Amount' }), { target: { value: '250.50' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(calls('POST')).toHaveLength(1));
    expect(JSON.parse(String((calls('POST')[0][1] as RequestInit).body))).toEqual(
      { day: '2026-10-01', kind: 'opening', amount: '250.50', currency: 'INR', note: null });
    await noViolations(container);
  });
});
