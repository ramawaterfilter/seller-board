import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StockFeeds } from './StockFeeds.Layout';

const feed = { id: 'f1', name: 'SYNTH sheet', url: 'https://feeds.example.test/s.csv', active: true, interval_minutes: 360,
  last_run_at: '2026-12-16T06:00:00+00:00', last_status: 'INVALID_ROWS', last_rows: 2, revision: 1,
  last_run: { trigger: 'schedule', status: 'INVALID_ROWS', rows: 2, snapshots: 0, created_at: '2026-12-16T06:00:00+00:00',
    problems: [{ row: 3, field: 'sku', message: 'No product with this SKU.' }], locations: ['SYNTH Bay'] } };
let runReply: object = {};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (init?.method === 'POST' && /\/(validate|run)$/.test(String(url))) return new Response(JSON.stringify(runReply), { status: 200 });
  if (init?.method && init.method !== 'GET') return new Response('{}', { status: 200 });
  return new Response(JSON.stringify({ items: [feed] }), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'c', preview: false, readOnly: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);

describe('REQ-056 stock feeds (WP-15)', () => {
  it('validates, runs, shows problems and adds a feed', async () => {
    const { container } = render(<StockFeeds {...props} />);
    await screen.findByText('Every 6 hours');
    expect(screen.getByText('Invalid rows')).toBeTruthy();  // badge in sentence case, not the API code
    runReply = { status: 'ok', rows: 2, valid_rows: 2, snapshots: 0, skipped: {}, problems: [], locations: ['SYNTH Bay'] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate SYNTH sheet' }));
    await screen.findByText('SYNTH sheet: 2 rows OK · ready to run');
    runReply = { status: 'INVALID_ROWS', rows: 2, valid_rows: 1, snapshots: 0, skipped: {}, locations: [],
      problems: [{ row: 2, field: 'location', message: 'Location is not mapped to a warehouse yet.' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Run SYNTH sheet now' }));
    await screen.findByText('Location is not mapped to a warehouse yet.');
    expect(screen.getByText('SYNTH sheet: invalid rows · 1 problem, nothing written')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Show problems of SYNTH sheet' }));
    await screen.findByText('No product with this SKU.');
    fireEvent.change(screen.getByRole('textbox', { name: 'Feed name' }), { target: { value: 'SYNTH 3PL' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Published CSV address (https)' }), { target: { value: 'https://feeds.example.test/b.csv' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Refresh' }), { target: { value: '1440' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add feed' }));
    await waitFor(() => expect(writes()).toContainEqual([expect.stringContaining('/inventory/stock-feeds'),
      { name: 'SYNTH 3PL', url: 'https://feeds.example.test/b.csv', interval_minutes: 1440 }]));
    expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
  });
});
