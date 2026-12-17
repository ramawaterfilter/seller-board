import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER, type ReportFilter } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { DataQualityBar } from './DataQualityBar.Component';
import type { DataQuality } from './DataQualityBar.Types';

const money = (amount: string) => ({ amount, currency: 'INR' });
const ISSUES: DataQuality = {
  status: 'issues', issue_count: 3, from: '2026-12-01', to: '2026-12-15', currency: 'INR',
  checks: [
    { code: 'COGS_MISSING', label: 'Missing COGS', severity: 'error', count: 3, amount: null, share: null,
      detail: '3 products have no cost batch', screen: 'SCR-020', source: null },
    { code: 'UNCLASSIFIED_FEE', label: 'Unclassified fees', severity: 'warning', count: 1, amount: money('125.5000'),
      share: null, detail: 'Fee code not mapped', screen: null, source: 'shopify' },
    { code: 'SHIPPING_ESTIMATE', label: 'Estimated shipping', severity: 'info', count: null, amount: null,
      share: '0.6200', detail: 'Shipping from profile', screen: null, source: null },
  ],
  sources: [{ source: 'Amazon Ads', store_id: 's1', store_name: 'Amazon India (SYNTH)', last: '2026-12-14T03:00:00+00:00',
    age_hours: 30, status: 'STALE' }],
};
const FRESH: DataQuality = { ...ISSUES, status: 'fresh', issue_count: 0, checks: [], sources: [] };

let quality: DataQuality | { status: number } = ISSUES;
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  void _init;
  if (String(url).startsWith('/api/v1/data-quality')) {
    return 'status' in quality && typeof quality.status === 'number'
      ? new Response(JSON.stringify({ error: { code: 'X', message: 'no', details: {}, trace_id: 't' } }), { status: quality.status })
      : new Response(JSON.stringify(quality), { status: 200 });
  }
  return new Response('{}', { status: 404 });
});

beforeEach(() => {
  quality = ISSUES; fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); localStorage.clear();
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const session = { workspace: 'ws-1', preview: false, onSessionExpired: vi.fn() };
function wrap(node: React.ReactNode, filter: ReportFilter = DEFAULT_FILTER) {
  return <FilterContext.Provider value={{ filter, setFilter: () => undefined }}>{node}</FilterContext.Provider>;
}
const urls = (prefix: string) => fetchMock.mock.calls.map(([u]) => String(u)).filter(u => u.startsWith(prefix));

describe('REQ-081', () => {
  describe('SCR-130 data-quality bar', () => {
    const go = vi.fn();
    const bar = (filter?: ReportFilter) => wrap(<DataQualityBar {...session} go={go} />, filter);

    it('shows the issue pill, expands to chips and navigates from a chip with a screen', async () => {
      render(bar());
      const pill = await screen.findByRole('button', { name: /3 issues/ });
      expect(pill.getAttribute('aria-expanded')).toBe('false');
      expect(fetchMock.mock.calls[0][1]?.headers).toMatchObject({ 'X-Workspace-Id': 'ws-1' });
      fireEvent.click(pill);
      expect(localStorage.getItem('rci.quality.expanded')).toBe('1');
      const chips = within(screen.getByRole('list', { name: 'Data quality checks' })).getAllByRole('listitem');
      expect(chips.map(c => c.textContent)).toEqual([
        'Missing COGS3Error', 'Unclassified fees · shopify1₹125.50Warning', 'Estimated shipping62.0%Info']);
      // null count / amount render nothing, never "0"
      expect(chips[2].querySelectorAll('[data-value]')).toHaveLength(1);
      fireEvent.click(screen.getByRole('button', { name: /Missing COGS/ }));
      expect(go).toHaveBeenCalledWith('SCR-020');
      expect(screen.getByText(/stale 30 h/)).toBeDefined();
      expect(screen.getByText(/3 issues detected/)).toBeDefined();
    });

    it('shows "Fresh" with no checks and remembers the expanded choice', async () => {
      quality = FRESH; localStorage.setItem('rci.quality.expanded', '1');
      render(bar());
      expect((await screen.findByRole('button', { name: /Fresh/ })).getAttribute('aria-expanded')).toBe('true');
      expect(screen.getByText('No open issues')).toBeDefined();
    });

    it('shows source errors and a quiet unavailable line on failure (never zeros)', async () => {
      quality = { ...ISSUES, status: 'error' };
      render(bar());
      expect(await screen.findByRole('button', { name: /Source error/ })).toBeDefined();
      cleanup();
      quality = { status: 500 };
      render(bar());
      // a 500 is retried once (useApiGet RETRY_MS) before the quiet unavailable line shows
      expect(await screen.findByText('Data quality unavailable', {}, { timeout: 6000 })).toBeDefined();
    }, 10_000);

    it('hands a 401 to the session-expired path', async () => {
      quality = { status: 401 };
      session.onSessionExpired.mockClear();
      render(bar());
      await waitFor(() => expect(session.onSessionExpired).toHaveBeenCalled());
    });

    it('refetches when the filters change', async () => {
      const { rerender } = render(bar());
      await screen.findByRole('button', { name: /3 issues/ });
      rerender(bar({ ...DEFAULT_FILTER, channel: 'shopify' }));
      await waitFor(() => expect(urls('/api/v1/data-quality')).toEqual([
        '/api/v1/data-quality?period=mtd', '/api/v1/data-quality?channel=shopify&period=mtd']));
    });

    it('keeps the quiet note in preview mode without calling the API', () => {
      render(wrap(<DataQualityBar {...session} preview go={go} note="Preview note" />));
      expect(screen.getByText('Preview note')).toBeDefined();
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('passes axe collapsed and expanded', async () => {
      const { container } = render(bar());
      await screen.findByRole('button', { name: /3 issues/ });
      expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
      fireEvent.click(screen.getByRole('button', { name: /3 issues/ }));
      expect((await axe.run(container)).violations.map(v => v.id)).toEqual([]);
    });
  });
});
