import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { Schedules } from './Schedules.Layout';

const CATALOGUE = { items: [{ code: 'dashboard_by_month', title: 'Dashboard by month' }, { code: 'pnl', title: 'Profit & loss' }] };
const SCHEDULES = { items: [{ id: 's1', name: 'Weekly P&L', report_code: 'pnl', frequency: 'weekly', hour: 6, timezone: 'Asia/Kolkata',
  format: 'xlsx', destination: 'signed_link', destination_ref: null, delivery: 'signed link', link_expires_at: '2027-01-14T00:00:00+00:00',
  last_run_at: null, next_run_at: '2026-12-21T00:30:00+00:00', enabled: true, revision: 1 }] };
const routes: [string, unknown][] = [['/report-schedules/run-due', { ran: [{ schedule: 'Weekly P&L', rows: 3, delivered: true }] }],
  ['/report-schedules?', SCHEDULES], ['/reports', CATALOGUE]];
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
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    await waitFor(() => expect(calls('DELETE')[0][0]).toContain('/report-schedules/s1?revision=1'));
    cleanup();
    withFilter(<Schedules {...props} readOnly />);
    await screen.findByRole('rowheader', { name: /Weekly P&L/ });
    expect(screen.queryByRole('button', { name: 'Run due now' })).toBeNull();
    expect(screen.queryByRole('form', { name: 'New schedule' })).toBeNull();
  });
});
