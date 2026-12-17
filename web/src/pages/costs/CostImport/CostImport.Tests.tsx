import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CostImport } from './CostImport.Layout';

let importReply: object = {};
let feedsReply: object[] = [];
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (init?.method === 'POST' && u.endsWith('/cost-import')) return new Response(JSON.stringify(importReply), { status: 200 });
  if (init?.method && init.method !== 'GET') return new Response(JSON.stringify({ ok: true }), { status: 200 });
  const body = { items: u.endsWith('/cogs-feeds') ? feedsReply : [] };
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const props = { workspace: 'ws', csrf: 'c', preview: false, readOnly: false, onSessionExpired: () => undefined };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method && i.method !== 'GET').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-026 / REQ-027 cost import and feeds (SCR-023 / SCR-025)', () => {
  it('applies only after a clean validation of the same content', async () => {
    const { container } = render(<CostImport {...props} />);
    fireEvent.change(screen.getByRole('textbox', { name: 'CSV content' }), { target: { value: 'sku,receipt_date,unit_cost,currency\nX,2026-10-01,1,INR' } });
    importReply = { rows: 1, valid_rows: 0, errors: [{ row: 2, field: 'sku', message: 'No product with this SKU or Shopify id.' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await screen.findByText('No product with this SKU or Shopify id.');
    expect((screen.getByRole('button', { name: 'Apply costs' }) as HTMLButtonElement).disabled).toBe(true);
    importReply = { rows: 1, valid_rows: 1, errors: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Apply costs' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getByRole('textbox', { name: 'Feed name' }), { target: { value: 'SYNTH sheet' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Published CSV address (https)' }), { target: { value: 'https://feeds.example.test/c.csv' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add feed' }));
    await waitFor(() => expect(writes().some(([u]) => u.endsWith('/cogs-feeds'))).toBe(true));
    await clean(container);
  });

  it('shows the persisted row errors of a failed feed run', async () => {
    feedsReply = [{ id: 'f1', name: 'SYNTH sheet', url: 'https://feeds.example.test/c.csv', active: true, last_run_at: '2026-12-16T06:00:00+00:00',
      last_status: 'IMPORT_HAS_ERRORS', last_rows: null, revision: 1,
      last_errors: [{ row: 3, field: 'ean', code: 'AMBIGUOUS_MATCH', message: 'This identifier points at more than one product.' }] }];
    const { container } = render(<CostImport {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Show problems of SYNTH sheet' }));
    await screen.findByText('This identifier points at more than one product.');
    expect(screen.getByRole('table', { name: 'Feed problems' })).toBeTruthy();
    await clean(container);
    feedsReply = [];
  });
});
