import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { ReportsCatalogue } from './ReportsCatalogue.Layout';

const CATALOGUE = { items: [{ code: 'dashboard_by_month', title: 'Dashboard by month' }, { code: 'pnl', title: 'Profit & loss' }] };
const EXPORTS = { items: [{ id: 'e1', report_code: 'pnl', format: 'xlsx', rows: 12, file_name: 'pnl-2026-10.xlsx', size: 900,
  created_at: '2026-12-15T06:00:00+00:00', schedule_id: null }] };
const routes: [string, unknown][] = [['/reports/pnl/run', { export_id: 'e2', file_name: 'pnl.xlsx', rows: 3, format: 'xlsx' }],
  ['/reports', CATALOGUE], ['/exports', EXPORTS]];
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
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const withFilter = (node: React.ReactNode) => render(<FilterContext.Provider
  value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>{node}</FilterContext.Provider>);
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', readOnly: false };
const calls = (method: string) => fetchMock.mock.calls.filter(([, i]) => (i?.method ?? 'GET') === method).map(([u, i]) => [String(u), i]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-150 / REQ-152 Reports catalogue (SCR-110)', () => {
  it('runs and downloads a stored export with the shared filter, and lists history', async () => {
    const { container } = withFilter(<ReportsCatalogue {...props} />);
    await screen.findByRole('rowheader', { name: /pnl-2026-10.xlsx/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Report' }), { target: { value: 'pnl' } });
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    await waitFor(() => expect(calls('GET').some(([u]) => (u as string).includes('/exports/e2'))).toBe(true));
    const [url, init] = calls('POST')[0];
    expect(url).toContain('/reports/pnl/run');
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({ format: 'xlsx', params: { period: 'mtd' } });
    await noViolations(container);
  });

  it('streams without storing when read only', async () => {
    withFilter(<ReportsCatalogue {...props} readOnly />);
    await screen.findByRole('rowheader', { name: /pnl-2026-10.xlsx/ });
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    await waitFor(() => expect(calls('GET').some(([u]) => (u as string).includes('/reports/dashboard_by_month/export?period=mtd&format=xlsx'))).toBe(true));
    expect(calls('POST')).toHaveLength(0);
  });
});
