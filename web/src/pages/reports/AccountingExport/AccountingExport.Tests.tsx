import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { AccountingExport } from './AccountingExport.Layout';

const ACCOUNTS = { items: [{ pnl_line: 'sales', default: 'Sales', account: 'Sales' }, { pnl_line: 'cogs', default: 'Cost of goods sold', account: 'COGS' }] };
const routes: [string, unknown][] = [['/finance/accounts', ACCOUNTS]];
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
