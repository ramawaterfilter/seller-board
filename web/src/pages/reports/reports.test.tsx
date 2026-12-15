import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER, FilterContext } from '../../shell/filters';
import { AccountingExport, Cashflow, ReportsCatalogue, Schedules } from './Reports';

const inr = (amount: string) => ({ amount, currency: 'INR' });
const CATALOGUE = { items: [{ code: 'dashboard_by_month', title: 'Dashboard by month' }, { code: 'pnl', title: 'Profit & loss' }] };
const EXPORTS = { items: [{ id: 'e1', report_code: 'pnl', format: 'xlsx', rows: 12, file_name: 'pnl-2026-10.xlsx', size: 900,
  created_at: '2026-12-15T06:00:00+00:00', schedule_id: null }] };
const SCHEDULES = { items: [{ id: 's1', name: 'Weekly P&L', report_code: 'pnl', frequency: 'weekly', hour: 6, timezone: 'Asia/Kolkata',
  format: 'xlsx', destination: 'signed_link', destination_ref: null, delivery: 'signed link', link_expires_at: '2027-01-14T00:00:00+00:00',
  last_run_at: null, next_run_at: '2026-12-21T00:30:00+00:00', enabled: true, revision: 1 }] };
const CASH = { currency: 'INR', from: '2026-09-01', to: '2026-10-31', fx_missing: false, forecast_next_net: inr('1000.0000'),
  forecast_closing: inr('6000.0000'), rows: [
    { month: '2026-09', complete: true, opening: inr('0.0000'), payouts: inr('9000.0000'), investments: inr('0.0000'), expenses: inr('-3000.0000'),
      goods: inr('-2000.0000'), dividends: inr('0.0000'), net: inr('4000.0000'), closing: inr('4000.0000') },
    { month: '2026-10', complete: false, opening: inr('4000.0000'), payouts: null, investments: inr('0.0000'), expenses: inr('-1000.0000'),
      goods: inr('0.0000'), dividends: inr('0.0000'), net: null, closing: null }],
  entries: [{ id: 'x1', day: '2026-09-01', kind: 'opening', amount: inr('500.0000'), note: null, revision: 1 }] };
const ACCOUNTS = { items: [{ pnl_line: 'sales', default: 'Sales', account: 'Sales' }, { pnl_line: 'cogs', default: 'Cost of goods sold', account: 'COGS' }] };
const routes: [string, unknown][] = [['/reports/pnl/run', { export_id: 'e2', file_name: 'pnl.xlsx', rows: 3, format: 'xlsx' }],
  ['/report-schedules/run-due', { ran: [{ schedule: 'Weekly P&L', rows: 3, delivered: true }] }],
  ['/report-schedules?', SCHEDULES],
  ['/reports', CATALOGUE], ['/exports', EXPORTS], ['/finance/cashflow?', CASH], ['/finance/accounts', ACCOUNTS]];
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (u.includes('/export') && !u.endsWith('/exports') && (!init?.method || init.method === 'GET') && !u.includes('/exports?')) {
    return new Response('a,b\n1,2\n', { status: 200, headers: { 'content-disposition': 'attachment; filename="file.csv"' } });
  }
  const hit = routes.find(([p]) => u.includes(p) || `${u}?`.includes(p));
  if (init?.method === 'DELETE') return new Response(null, { status: 204 });
  if (init?.method === 'POST' && u.endsWith('/report-schedules')) {
    return new Response(JSON.stringify({ ...SCHEDULES.items[0], id: 's2', link: '/api/v1/exports/shared/tok' }), { status: 201 });
  }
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

describe('REQ-151 Schedules (SCR-111)', () => {
  it('creates a private-link schedule and shows the link once', async () => {
    const { container } = withFilter(<Schedules {...props} />);
    await screen.findByRole('rowheader', { name: /Weekly P&L/ });
    fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), { target: { value: 'Monthly' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    const link = await screen.findByRole('textbox', { name: 'Private link' });
    expect((link as HTMLInputElement).value).toContain('/api/v1/exports/shared/tok');
    const body = JSON.parse(String((calls('POST')[0][1] as RequestInit).body));
    expect(body).toMatchObject({ name: 'Monthly', hour: 6, destination: 'signed_link', destination_ref: null });
    await noViolations(container);
  });

  it('deletes with the revision and has no write controls when read only', async () => {
    withFilter(<Schedules {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Weekly P&L' }));
    await waitFor(() => expect(calls('DELETE')[0][0]).toContain('/report-schedules/s1?revision=1'));
    cleanup();
    withFilter(<Schedules {...props} readOnly />);
    await screen.findByRole('rowheader', { name: /Weekly P&L/ });
    expect(screen.queryByRole('button', { name: 'Run due now' })).toBeNull();
    expect(screen.queryByRole('form', { name: 'New schedule' })).toBeNull();
  });
});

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

describe('REQ-154 Accounting export (SCR-113)', () => {
  it('saves only changed accounts and downloads the journal', async () => {
    const { container } = withFilter(<AccountingExport {...props} />);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Account for cogs' }), { target: { value: '5000 COGS' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping' }));
    await waitFor(() => expect(calls('PUT')).toHaveLength(1));
    expect(JSON.parse(String((calls('PUT')[0][1] as RequestInit).body))).toEqual({ accounts: { cogs: '5000 COGS' } });
    fireEvent.click(screen.getByRole('button', { name: 'Download journal CSV' }));
    await waitFor(() => expect(calls('GET').some(([u]) => (u as string).includes('/finance/accounting-export?period=mtd'))).toBe(true));
    await noViolations(container);
  });
});
