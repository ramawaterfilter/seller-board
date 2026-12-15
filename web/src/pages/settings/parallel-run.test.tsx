import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Diagnostics } from './Diagnostics';
import { ParallelRun } from './ParallelRun';

const summary = { imports: 1, results: 3, within: 1, out_of_tolerance: 2, unexplained: 1 };
const run = (id: string, name: string, extra = {}) => ({ id, store_id: 's1', store_name: 'SYNTH Store IN', currency: 'INR', name,
  starts_on: '2026-10-01', ends_on: '2026-11-30', settings_profile: 'mirror', status: 'running', created_by_email: 'maker@example.test',
  signed_off_by_email: null, signed_off_at: null, revision: 3, summary, ...extra });
const RUNS = { items: [run('r1', 'Oct–Nov mirror'), run('r2', 'Oct–Nov configured', { settings_profile: 'as_configured' })] };
const detail = (id: string, met: boolean) => ({ ...RUNS.items.find(r => r.id === id)!,
  exit_criteria: { met, months: ['2026-10', '2026-11'], checks: [
    { code: 'TWO_CLOSED_MONTHS', label: 'Two consecutive closed months', passed: true, detail: '2026-10, 2026-11' },
    { code: 'ALL_EXPLAINED', label: 'Every out-of-tolerance row explained', passed: met, detail: met ? 'All explained' : '1 row unexplained' }] },
  imports: [{ id: 'i1', file_name: 'dashboard-month.csv', export_kind: 'dashboard_by_month', period_from: '2026-10-01', period_to: '2026-11-30',
    row_count: 2, status: 'parsed', errors: [], ignored_columns: [], imported_at: '2026-12-01T05:00:00+00:00' }] });
const RESULTS = { currency: 'INR', items: [
  { id: '11', grain: 'month', grain_key: '2026-11', metric_code: 'sales', ours: null, theirs: '1234.5600', diff: null, diff_pct: null,
    within_tolerance: false, explained_by: null, explanation: null, reviewed_by_email: null, reviewed_at: null },
  { id: '12', grain: 'month', grain_key: '2026-10', metric_code: 'orders', ours: '41.0000', theirs: '41.0000', diff: '0.0000', diff_pct: '0.000000',
    within_tolerance: true, explained_by: null, explanation: null, reviewed_by_email: null, reviewed_at: null },
  { id: '13', grain: 'month', grain_key: '2026-10', metric_code: 'net_profit', ours: '5000.0000', theirs: '4900.0000', diff: '100.0000', diff_pct: '0.020408',
    within_tolerance: false, explained_by: null, explanation: null, reviewed_by_email: null, reviewed_at: null }] };
const TOL = { items: [{ metric_code: 'sales', grain: 'month', abs_tolerance: '500.0000', pct_tolerance: '0.001000', currency: 'INR', source: 'default' }] };
const STORES = { stores: [{ id: 's1', name: 'SYNTH Store IN', currency: 'INR', channel: 'shopify', active: true }] };
const BAD = { id: null, file_name: 'x.csv', export_kind: 'dashboard_by_month', period_from: '2026-10-01', period_to: '2026-10-31', row_count: 2,
  status: 'rejected', errors: [{ row: 3, field: 'Sales', code: 'NOT_A_NUMBER', message: 'Sales is not a number' }], ignored_columns: ['Coupons'],
  imported_at: '2026-12-15T05:00:00+00:00' };

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const method = init?.method ?? 'GET';
  if (method === 'POST' && u.endsWith('/imports')) {
    const b = JSON.parse(String(init!.body));
    return json({ import: b.content.includes('bad') ? BAD : { ...BAD, id: b.validate_only ? null : 'i2', status: 'parsed', errors: [], ignored_columns: [] },
      already_applied: false, compared: b.validate_only ? 0 : 24 });
  }
  if (method === 'POST' && u.endsWith('/sign-off'))
    return json({ error: { code: 'SECOND_PERSON_REQUIRED', message: "A different person from the run's creator must sign off.", details: {}, trace_id: 't' } }, 403);
  if (method === 'PATCH') return json({ ...RESULTS.items[2], ...JSON.parse(String(init!.body)) });
  if (u.includes('/results')) return json(RESULTS);
  if (u.endsWith('/parallel-runs/r1')) return json(detail('r1', false));
  if (u.endsWith('/parallel-runs/r2')) return json(detail('r2', true));
  if (u.endsWith('/parallel-runs')) return json(RUNS);
  if (u.endsWith('/parallel-run-tolerances')) return json(TOL);
  if (u.endsWith('/stores')) return json(STORES);
  return json({});
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const grants = [{ function_code: 'profit.read', product_scope: '*', market_scope: '*' }, { function_code: 'costing.write', product_scope: '*', market_scope: '*' }];
const props = { workspace: 'ws', csrf: 'csrf-1', grants, preview: false, onSessionExpired: () => undefined };
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);
const posts = (suffix: string) => fetchMock.mock.calls.filter(([u, i]) => i?.method && i.method !== 'GET' && String(u).endsWith(suffix));

describe('REQ-083 parallel run (SCR-114, CALC-051)', () => {
  it('opens from the Diagnostics tab, lists runs and selects one', async () => {
    const { container } = render(<Diagnostics {...props} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Parallel run' }));
    await screen.findByRole('heading', { name: 'Oct–Nov mirror' });
    expect(screen.getByText(/created by maker@example.test/).textContent).toContain("Mirror the reference tool's settings");
    fireEvent.click(screen.getByRole('button', { name: 'Open Oct–Nov configured' }));
    await screen.findByRole('heading', { name: 'Oct–Nov configured' });
    expect(fetchMock.mock.calls.some(([u]) => String(u) === '/api/v1/parallel-runs/r2/results?grain=month&status=all')).toBe(true);
    await clean(container);
  });

  it('validation problems show the table and ignored columns and keep Import disabled', async () => {
    render(<ParallelRun {...props} />);
    await screen.findByRole('heading', { name: 'Oct–Nov mirror' });
    const importBtn = screen.getByRole('button', { name: 'Import and compare' }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText('CSV content'), { target: { value: 'Date,Sales\nbad' } });
    fireEvent.click(screen.getByRole('button', { name: 'Validate' }));
    const problem = (await screen.findByText('Sales is not a number')).closest('tr')!;
    expect(within(problem).getByText('3')).toBeDefined();
    expect(screen.getByText(/Columns not recognised: Coupons; exact export headers of the reference tool are not verified yet/)).toBeDefined();
    expect(importBtn.disabled).toBe(true);

    fireEvent.change(screen.getByLabelText('CSV content'), { target: { value: 'Date,Sales\n2026-10,100' } });
    fireEvent.click(screen.getByRole('button', { name: 'Validate' }));
    await waitFor(() => expect(importBtn.disabled).toBe(false));
    fireEvent.click(importBtn);
    await screen.findByText('2 rows imported · 24 values compared');
    const bodies = posts('/parallel-runs/r1/imports').map(([, i]) => JSON.parse(String(i!.body)));
    expect(bodies.map(b => b.validate_only)).toEqual([true, true, false]);
    expect(bodies[2]).toEqual({ file_name: 'reference-export.csv', export_kind: 'dashboard_by_month', content: 'Date,Sales\n2026-10,100', validate_only: false });
  });

  it('renders — for a null value, never 0, and PATCHes an explanation', async () => {
    const { container } = render(<ParallelRun {...props} />);
    const row = (await screen.findByRole('rowheader', { name: '2026-11' })).closest('tr')!;
    expect(within(row).getAllByText('—').length).toBe(3);
    expect(row.textContent).not.toMatch(/\b0\b/);
    expect(within(row).getByText('₹1,234.56')).toBeDefined();
    expect(within(row).getByText('Out of tolerance')).toBeDefined();
    const counts = screen.getAllByRole('rowheader', { name: '2026-10' })[0].closest('tr')!;
    expect(within(counts).getAllByText('41').length).toBe(2);
    expect(within(counts).getByText('Within tolerance')).toBeDefined();
    await clean(container);

    fireEvent.click(screen.getByRole('button', { name: 'Explain Net profit 2026-10' }));
    const form = screen.getByRole('form', { name: 'Explain Net profit 2026-10' });
    fireEvent.change(within(form).getByLabelText('Reason'), { target: { value: 'timing_lag' } });
    fireEvent.change(within(form).getByLabelText('Explanation'), { target: { value: 'Refund booked in November' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save explanation' }));
    await waitFor(() => expect(posts('/parallel-runs/r1/results/13').length).toBe(1));
    const [, init] = posts('/parallel-runs/r1/results/13')[0];
    expect(init!.method).toBe('PATCH');
    expect(JSON.parse(String(init!.body))).toEqual({ explained_by: 'timing_lag', explanation: 'Refund booked in November' });
    expect((init!.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-1');
  });

  it('keeps Sign off disabled until exit criteria are met and explains SECOND_PERSON_REQUIRED', async () => {
    render(<ParallelRun {...props} />);
    await screen.findByRole('heading', { name: 'Oct–Nov mirror' });
    expect((screen.getByRole('button', { name: 'Sign off' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('1 row unexplained')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Open Oct–Nov configured' }));
    await screen.findByRole('heading', { name: 'Oct–Nov configured' });
    const signOff = screen.getByRole('button', { name: 'Sign off' }) as HTMLButtonElement;
    await waitFor(() => expect(signOff.disabled).toBe(false));
    fireEvent.click(signOff);
    expect((await screen.findByRole('alert')).textContent).toContain("A different person from the run's creator must sign off.");
    expect(JSON.parse(String(posts('/parallel-runs/r2/sign-off')[0][1]!.body))).toEqual({ revision: 3 });
  });
});
