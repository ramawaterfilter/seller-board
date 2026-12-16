import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { Overview } from '../Overview';
import { Targets } from '.';

/* SCR-131 targets & budget vs actual (F-B15, REQ-082, GV-120). Synthetic amounts only. */
const inr = (amount: string) => ({ amount, currency: 'INR' });
const MONTHS = ['04', '05', '06', '07', '08', '09', '10', '11', '12', '01', '02', '03']
  .map((m, i) => `${i < 9 ? 2026 : 2027}-${m}`);
const empty = (period_key: string) => ({ period_key, target: null, target_id: null, revision: null, actual: null,
  variance: null, variance_pct: null, status: null });

let locked = false;
let putStatus = 200;
const grid = () => ({
  year: 2026, label: 'FY 2026-27', version: 'budget', locked, currency: 'INR', months: MONTHS,
  rows: [{ metric: 'sales', label: 'Sales', scope: { type: 'entity', legal_entity_id: 'e-in', channel_code: null },
    months: MONTHS.map(m => (m === '2026-10' ? {
      period_key: m, target: inr('1000000.0000'), target_id: 't-10', revision: 3, actual: inr('950000.0000'),
      variance: inr('-50000.0000'), variance_pct: '-0.0500', status: 'at_risk',
    } : empty(m))) }],
});
const progress = { items: [
  { metric: 'sales', target: inr('1000000.0000'), actual: inr('950000.0000'), progress: '0.9500', status: 'at_risk' },
  { metric: 'net_profit', target: null, actual: inr('1.0000'), progress: null, status: null },
] };

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = new URL(String(url), 'http://x');
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
  if (u.pathname.endsWith('/targets/progress')) return json(progress);
  if (u.pathname.endsWith('/targets/import')) {
    const body = JSON.parse(String(init?.body));
    return json({ rows: 1, problems: [], applied: !body.validate_only });
  }
  if (u.pathname.endsWith('/targets/lock')) { locked = true; return json({ locked: true }); }
  if (u.pathname.endsWith('/targets/copy-last-year')) return json({ created: 12 });
  if (u.pathname.endsWith('/targets') && init?.method === 'PUT') {
    if (putStatus === 409) return json({ error: { code: 'TARGET_VERSION_LOCKED', message: 'This target version is locked.', details: {}, trace_id: 't' } }, 409);
    return json(grid().rows[0].months[6]);
  }
  if (u.pathname.endsWith('/targets')) return json(grid());
  // Business overview payloads: none needed for the tile rule beyond an MTD tile.
  if (u.pathname.endsWith('/profit/tiles')) return json({ currency: 'INR', from: '2026-12-01', to: '2026-12-15', data_as_of: null,
    fx_rate_ids: [], stores: [], today: '2026-12-15', tiles: [{ key: 'mtd', from: '2026-12-01', to: '2026-12-15', prior: null,
      metrics: { sales: inr('950000.0000'), net_profit: inr('1.0000'), flags: [], status: 'fresh', orders: 1, units: 1, returned_units: 0 } }] });
  return json({ error: { code: 'NOT_FOUND', message: 'nf', details: {}, trace_id: 't' } }, 404);
});

beforeEach(() => { locked = false; putStatus = 200; fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function withFilter(node: React.ReactNode) {
  return render(<FilterContext.Provider value={{ filter: { ...DEFAULT_FILTER, entity: 'e-in' }, setFilter: () => undefined }}>
    {node}</FilterContext.Provider>);
}
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c' };
const loaded = () => screen.findByRole('table', { name: /Targets vs actual/ });

describe('REQ-082', () => {
  it('renders a 12-month grid with server variance, variance % and status icon + text', async () => {
    withFilter(<Targets {...props} readOnly={false} />);
    const table = await loaded();
    expect(within(table).getAllByRole('columnheader')).toHaveLength(13);
    const october = within(table).getByLabelText('Sales, October, target') as HTMLInputElement;
    expect(october.value).toBe('1000000.0000');
    const row = within(table).getByRole('rowheader', { name: 'Sales' }).closest('tr')!;
    expect(row.textContent).toContain('₹9,50,000.00');
    expect(row.textContent).toContain('-₹50,000.00');
    expect(row.textContent).toContain('-5.0%');
    expect(row.querySelector('.text-danger')?.textContent).toContain('-₹50,000.00');
    const badge = within(row).getByText('At risk');
    expect(badge.querySelector('svg')).not.toBeNull();
    const query = new URL(String(fetchMock.mock.calls.find(([u]) => /\/targets\?/.test(String(u)))![0]), 'http://x').searchParams;
    expect(Object.fromEntries(query)).toMatchObject({ version: 'budget', entity: 'e-in', channel: '' });
  });

  it('editing a target sends PUT with the revision and the typed decimal string', async () => {
    withFilter(<Targets {...props} readOnly={false} />);
    const input = within(await loaded()).getByLabelText('Sales, October, target');
    fireEvent.change(input, { target: { value: '1100000.00' } });
    fireEvent.blur(input);
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'PUT')).toBe(true));
    const [, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'PUT')!;
    expect(JSON.parse(String(init!.body))).toEqual({ scope_type: 'entity', legal_entity_id: 'e-in', channel_code: null,
      metric_code: 'sales', period_key: '2026-10', version: 'budget', target_value: '1100000.00', revision: 3 });
    expect(init!.headers).toMatchObject({ 'X-CSRF-Token': 'c' });
  });

  it('a 409 shows the server message and reloads the grid', async () => {
    putStatus = 409;
    withFilter(<Targets {...props} readOnly={false} />);
    const input = within(await loaded()).getByLabelText('Sales, October, target');
    const gets = () => fetchMock.mock.calls.filter(([u, i]) => /\/targets\?/.test(String(u)) && !i?.method).length;
    const before = gets();
    fireEvent.change(input, { target: { value: '5' } });
    fireEvent.blur(input);
    expect((await screen.findByRole('alert')).textContent).toContain('This target version is locked.');
    await waitFor(() => expect(gets()).toBeGreaterThan(before));
  });

  it('read-only users see targets as money, not inputs', async () => {
    withFilter(<Targets {...props} readOnly />);
    const table = await loaded();
    expect(within(table).queryByRole('textbox')).toBeNull();
    expect(table.textContent).toContain('₹10,00,000.00');
    expect(screen.queryByRole('button', { name: /Lock version/ })).toBeNull();
  });

  it('import validates first, then applies', async () => {
    withFilter(<Targets {...props} readOnly={false} />);
    await loaded();
    const apply = screen.getByRole('button', { name: /Apply targets/ }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText('CSV content'), { target: { value: 'metric,period_key,target,entity_id,channel\nsales,2026-11,1000.00,e-in,' } });
    expect(apply.disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect(apply.disabled).toBe(false));
    fireEvent.click(apply);
    expect(await screen.findByText(/targets applied/)).toBeDefined();
    const bodies = fetchMock.mock.calls.filter(([u]) => String(u).includes('/targets/import')).map(([, i]) => JSON.parse(String(i!.body)));
    expect(bodies.map(b => b.validate_only)).toEqual([true, false]);
  });

  it('lock asks for confirmation; the locked grid is read-only', async () => {
    withFilter(<Targets {...props} readOnly={false} />);
    await loaded();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    fireEvent.click(screen.getByRole('button', { name: /Lock version/ }));
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/targets/lock'))).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: /Lock version/ }));
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(await screen.findByText('Locked · read only')).toBeDefined();
    expect(screen.queryByLabelText('Sales, October, target')).toBeNull();
  });

  it('copy last year sends the uplift as a ratio string', async () => {
    withFilter(<Targets {...props} readOnly={false} />);
    await loaded();
    fireEvent.click(screen.getByRole('button', { name: /Copy last year \+10 %/ }));
    expect(await screen.findByText('12 targets copied from last year.')).toBeDefined();
    const [, init] = fetchMock.mock.calls.find(([u]) => String(u).includes('copy-last-year'))!;
    expect(JSON.parse(String(init!.body))).toMatchObject({ version: 'budget', uplift_pct: '0.1' });
  });

  it('the MTD tile on the Business overview shows the target rule only for metrics with a target', async () => {
    withFilter(<Overview workspace="ws-1" preview={false} onSessionExpired={() => undefined} />);
    const tile = await screen.findByRole('region', { name: 'Month to date profit metrics' });
    expect(await within(tile).findByText('Target 95%')).toBeDefined();
    expect(within(tile).getByRole('progressbar', { name: 'Sales target progress' }).getAttribute('value')).toBe('95');
    expect(within(tile).getAllByText(/^Target /)).toHaveLength(1); // net profit has no target
    expect(within(tile).getByText('At risk')).toBeDefined();
    expect(fetchMock.mock.calls.some(([u]) => String(u).startsWith('/api/v1/targets/progress?period=mtd&entity=e-in'))).toBe(true);
  });

  it('passes axe in light and dark themes', async () => {
    for (const theme of ['light', 'dark']) {
      document.documentElement.dataset.theme = theme;
      const { container } = withFilter(<Targets {...props} readOnly={false} />);
      await loaded();
      await screen.findByRole('list', { name: 'Month to date progress' });
      const results = await axe.run(container);
      expect(results.violations.map(v => `${v.id}: ${v.help}`), theme).toEqual([]);
      cleanup();
    }
    delete document.documentElement.dataset.theme;
  });
});
