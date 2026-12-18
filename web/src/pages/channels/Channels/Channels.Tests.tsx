import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Channels } from './Channels.Layout';

const CONN = { id: 'c1', shop_domain: 'synth-in.myshopify.com', country: 'IN', auth_mode: 'client_credentials', status: 'connected',
  shop_name: 'Shopify India (SYNTH)', currency: 'INR', timezone: 'Asia/Kolkata', scopes: [], last_success_at: null, last_error: null,
  revision: 1, store_id: null, sync_due: false, normalized_at: null, sync_runner: 'worker', next_sync_at: null };
const job = (over: Record<string, unknown>) => ({ id: 'j1', state: 'queued', queued_at: new Date().toISOString(), produced_raw_count: 0,
  error_code: null, params: {}, trigger: 'manual', ...over });
let conn: Record<string, unknown> = CONN;
let jobs: Record<string, unknown>[] = [];
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const body = u.endsWith('/connectors/shopify') ? { connections: [conn], demo_mode: false }
    : u.endsWith('/stores') ? { stores: [] }
    : u.endsWith('/jobs') ? { jobs }
    : u.endsWith('/sync') && init?.method === 'POST' ? { job_id: 'j1', state: 'queued', runner: conn.sync_runner }
    : { ok: true };
  return new Response(JSON.stringify(body), { status: 200 });
});
const jobPolls = () => fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/jobs')).length;
const GRANTS = [{ function_code: '*', product_scope: '*', market_scope: '*' }];
const view = () => render(<Channels workspace="ws" csrf="t" grants={GRANTS} preview={false} onSessionExpired={() => undefined} />);

beforeEach(() => { conn = CONN; jobs = []; fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe('REQ-123 Shopify sync in the background worker (SCR-100)', () => {
  it('queues Sync now for the worker and explains the schedule starts after it', async () => {
    const { container } = view();
    await screen.findByText('Automatic sync starts after your first manual sync');
    jobs = [job({})];
    fireEvent.click(screen.getByRole('button', { name: 'Sync now' }));
    await screen.findByText('Sync queued for the background worker. Progress appears on this store card.');
    await screen.findByText('Latest sync (Manual): Queued — the background worker will start it shortly');
    expect(screen.queryByText(/Is the worker running/)).toBeNull();
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('shows a running scheduled job and the next automatic sync', async () => {
    conn = { ...CONN, next_sync_at: '2026-12-15T12:00:00+05:30', sync_interval_hours: 6 };
    jobs = [job({ state: 'running', trigger: 'schedule' })];
    const { container } = view();
    await screen.findByText('Latest sync (Scheduled): Running in the background — you can leave this page');
    const line = screen.getByText(/Automatic sync: every 6 hours · next/);
    expect(line.querySelector('time')?.getAttribute('dateTime')).toBe('2026-12-15T12:00:00+05:30');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('hints quietly when a job stays queued for more than two minutes', async () => {
    jobs = [job({ queued_at: new Date(Date.now() - 3 * 60 * 1000).toISOString() })];
    const { container } = view();
    await screen.findByText('Is the worker running? See Stores & data sources help.');
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('shows a waiting retry and keeps Sync now available (spec §7.1)', async () => {
    jobs = [job({ state: 'retrying', attempt: 2, next_retry_at: '2026-12-16T20:05:00+05:30', error_code: 'SHOPIFY_UNAVAILABLE', trigger: 'schedule' })];
    const { container } = view();
    await screen.findByText('Latest sync (Scheduled): Failed; the worker will retry it automatically');
    expect(screen.getByText(/Retry 3 at/).querySelector('time')?.getAttribute('dateTime')).toBe('2026-12-16T20:05:00+05:30');
    expect(screen.getByRole('button', { name: 'Sync now' }).hasAttribute('disabled')).toBe(false);
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });

  it('says when a sync stopped after its retries', async () => {
    jobs = [job({ state: 'dead', error_code: 'SYNC_DEAD', trigger: 'schedule' })];
    view();
    await screen.findByText('Latest sync (Scheduled): Stopped after its automatic retries — check the connection, then Sync now');
  });

  it('clears the sync-status error by itself once the API answers again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    jobs = [job({ state: 'succeeded' })];
    let down = true;  // the API is restarting for the first poll
    const original = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      String(url).endsWith('/jobs') && down ? new Response('{}', { status: 502 }) : original(url, init));
    try {
      view();
      await screen.findByText(/Sync status could not be refreshed/);
      down = false;
      await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
      await vi.waitFor(() => expect(screen.queryByText(/Sync status could not be refreshed/)).toBeNull());
    } finally {
      fetchMock.mockImplementation(original);
    }
  });

  it('disconnects locally only after confirming, and names error codes in words', async () => {
    jobs = [job({ state: 'dead', error_code: 'SHOPIFY_UNAVAILABLE' })];
    view();
    await screen.findByText(/Shopify unavailable · Existing imported records are retained/);
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect locally' }));
    expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/state'))).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm disconnect' }));
    await vi.waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/state'))).toBe(true));
  });

  it('keeps inline mode text unchanged', async () => {
    conn = { ...CONN, sync_runner: 'inline' };
    jobs = [job({ queued_at: '2026-01-01T00:00:00+00:00' })];
    view();
    await screen.findByText('Latest sync: queued');
    expect(screen.queryByText(/Automatic sync/)).toBeNull();
    expect(screen.queryByText(/Manual|Scheduled/)).toBeNull();
    expect(screen.queryByText(/Is the worker running/)).toBeNull();
  });

  it('polls only while a job is queued or running', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    jobs = [job({ state: 'succeeded' })];
    view();
    await screen.findByText('Latest sync (Manual): succeeded');
    const idle = jobPolls();
    await act(() => vi.advanceTimersByTimeAsync(15000));
    expect(jobPolls()).toBe(idle);
    cleanup(); fetchMock.mockClear();
    jobs = [job({ state: 'running' })];
    view();
    await screen.findByText(/Running in the background/);
    const before = jobPolls();
    await act(() => vi.advanceTimersByTimeAsync(5100));
    expect(jobPolls()).toBeGreaterThan(before);
  });
});
