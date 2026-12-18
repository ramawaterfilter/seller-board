import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MissingData } from './MissingData.Component';
import type { QualityCheck } from '../DataQualityBar/DataQualityBar.Types';

const check = (code: string, count: number, screen: string | null = null): QualityCheck =>
  ({ code, label: code, severity: 'warning', count, amount: null, share: null, detail: `${code} detail`, screen, source: null });
const CHECKS = [check('COGS_MISSING', 2), check('SHIPPING_ESTIMATED', 1), check('UNCLASSIFIED_FEE', 1, 'SCR-032')];
const base = { kind: '', from: '2026-12-01', to: '2026-12-18', currency: 'INR', stores: [{ id: 's1', name: 'SYNTH UK' }] };
const BODIES: Record<string, unknown> = {
  cogs: { ...base, kind: 'cogs', total: 2, items: [
    { variant_id: 'v1', sku: 'SYNTH-A', title: 'Filter A', store: 'SYNTH UK', currency: 'GBP', units: 5, first_day: '2026-12-02', last_day: '2026-12-09' },
    { variant_id: 'v2', sku: null, title: 'No SKU', store: 'SYNTH UK', currency: 'GBP', units: 1, first_day: '2026-12-03', last_day: '2026-12-03' },
  ], unmapped: [{ store_id: 's1', store: 'SYNTH UK', channel_sku: 'Appstle_subscription_SYNTH', units: 9, orders: 9, first_day: '2026-12-01' }] },
  courier: { ...base, kind: 'courier', total: 1, items: [
    { order_id: 'o1', order_ref: '#1001', store: 'SYNTH UK', day: '2026-12-04', issue: 'missing' }] },
};
const fetchMock = vi.fn(async (url: string) => {
  if (String(url).startsWith('/api/v1/products')) return new Response(JSON.stringify({ items: [
    { variant_id: 'v9', sku: 'PKC2', title: 'KokoCarb Cartridges', hidden: false },
    { variant_id: 'v8', sku: 'OLD', title: 'Hidden one', hidden: true }] }), { status: 200 });
  const kind = new URL(String(url), 'http://x').searchParams.get('kind') ?? '';
  return new Response(JSON.stringify(BODIES[kind] ?? { ...base, kind, total: 0, items: [] }), { status: 200 });
});
const saved: { rows: unknown[][] }[] = [];
vi.mock('../../../utils/xlsx', () => ({ download: (_k: string, _f: string, _s: string, rows: unknown[][]) => saved.push({ rows }) }));

beforeEach(() => { fetchMock.mockClear(); saved.length = 0; vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const props = { open: true, onClose: vi.fn(), workspace: 'ws-1', onSessionExpired: vi.fn(), query: 'period=mtd',
  checks: CHECKS, go: vi.fn(), onChanged: vi.fn() };

describe('REQ-081', () => {
  describe('SCR-130 missing data dialog', () => {
    it('lists the products without COGS and downloads them as a cost CSV', async () => {
      render(<MissingData {...props} renderCogsUpload={() => <p>cost upload</p>} />);
      expect(screen.getByRole('tab', { name: 'COGS (2)' }).getAttribute('aria-selected')).toBe('true');
      expect(screen.getByRole('tab', { name: 'Courier (1)' })).toBeDefined();
      expect(await screen.findByText('SYNTH-A')).toBeDefined();
      expect(String(fetchMock.mock.calls[0][0])).toContain('/data-quality/items?kind=cogs&period=mtd');
      expect(screen.getByText('cost upload')).toBeDefined();
      fireEvent.click(screen.getByRole('button', { name: /Download as cost CSV/ }));
      expect(saved[0].rows).toEqual([
        ['sku', 'receipt_date', 'unit_cost', 'currency', 'comment'],
        ['SYNTH-A', '2026-12-02', '', 'GBP', 'Filter A'],  // the row without a SKU cannot be imported
      ]);
    });

    it('shows courier orders and passes the stores to the courier upload', async () => {
      const upload = vi.fn(() => <p>courier upload</p>);
      render(<MissingData {...props} renderCourierUpload={upload} />);
      fireEvent.click(screen.getByRole('tab', { name: 'Courier (1)' }));
      expect(await screen.findByText('#1001')).toBeDefined();
      expect(screen.getByText('Not counted')).toBeDefined();
      expect(upload).toHaveBeenCalledWith([{ id: 's1', name: 'SYNTH UK' }], expect.any(Function));
    });

    it('has no upload areas for read-only users and links the other checks', async () => {
      render(<MissingData {...props} />);
      await screen.findByText('SYNTH-A');
      expect(screen.queryByText('cost upload')).toBeNull();
      fireEvent.click(screen.getByRole('tab', { name: 'Other (1)' }));
      fireEvent.click(screen.getByRole('button', { name: /Fix/ }));
      expect(props.go).toHaveBeenCalledWith('SCR-032');
      expect(props.onClose).toHaveBeenCalled();
    });

    it('maps an unmatched SKU to a visible product and refreshes', async () => {
      const mapSku = vi.fn(async () => ({}));
      render(<MissingData {...props} mapSku={mapSku} />);
      expect(await screen.findByRole('rowheader', { name: 'Appstle_subscription_SYNTH' })).toBeDefined();
      const pick = await screen.findByRole('combobox', { name: 'Product for Appstle_subscription_SYNTH' });
      await screen.findByRole('option', { name: 'KokoCarb Cartridges · PKC2' });
      expect(screen.queryByRole('option', { name: /Hidden one/ })).toBeNull();
      fireEvent.change(pick, { target: { value: 'v9' } });
      fireEvent.click(screen.getByRole('button', { name: /Map Appstle_subscription_SYNTH/ }));
      await waitFor(() => expect(mapSku).toHaveBeenCalledWith('s1', 'Appstle_subscription_SYNTH', 'v9'));
      await waitFor(() => expect(props.onChanged).toHaveBeenCalled());
    });

    it('fetches nothing while closed', async () => {
      render(<MissingData {...props} open={false} />);
      await waitFor(() => expect(fetchMock).not.toHaveBeenCalled());
    });
  });
});
