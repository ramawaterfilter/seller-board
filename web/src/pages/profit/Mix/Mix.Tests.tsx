import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FILTER } from '../../../utils/reportFilter';
import { FilterContext } from '../../../hooks/useReportFilter';
import { Mix } from '.';

/* SCR-121 (F-M07; REQ-112, REQ-181). Synthetic GV-114 shaped figures only. */
const inr = (amount: string) => ({ amount, currency: 'INR' });
const gbp = (amount: string) => ({ amount, currency: 'GBP' });
const CH = ['amazon', 'shopify', 'b2b_external', 'b2b_intercompany', 'other'];
const pair = (entity: ReturnType<typeof inr> | null, reporting: ReturnType<typeof inr> | null) => ({ entity, reporting });
const cells = (values: Record<string, [ReturnType<typeof inr> | null, ReturnType<typeof inr> | null]>) =>
  Object.fromEntries(Object.entries(values).map(([k, [e, r]]) => [k, pair(e, r)]));

let flags: string[] = [];
let unrealised: Record<string, unknown> = {};
const payload = () => ({
  currency: 'INR', from: '2026-12-01', to: '2026-12-15', basis: 'compat', fx: 'ledger', channels: CH,
  rows: [
    { kind: 'entity', entity_id: 'e-in', entity_name: 'India SYNTH', entity_currency: 'INR',
      cells: cells({ amazon: [inr('100000.0000'), inr('100000.0000')], shopify: [inr('80000.0000'), inr('80000.0000')],
        b2b_external: [null, null], b2b_intercompany: [inr('40000.0000'), inr('40000.0000')], other: [null, null],
        total: [inr('220000.0000'), inr('220000.0000')] }),
      shares: { amazon: '0.4545', shopify: '0.3636', b2b_external: null, b2b_intercompany: '0.1818', other: null } },
    { kind: 'entity', entity_id: 'e-uk', entity_name: 'UK SYNTH', entity_currency: 'GBP',
      cells: cells({ amazon: [gbp('550.0000'), inr('60000.0000')], total: [gbp('550.0000'), inr('60000.0000')] }),
      shares: { amazon: '1.0000' } },
    { kind: 'elimination', entity_id: null, entity_name: '', entity_currency: null,
      cells: cells({ b2b_intercompany: [null, inr('-40000.0000')], total: [null, inr('-40000.0000')] }), shares: {} },
    { kind: 'consolidated', entity_id: null, entity_name: '', entity_currency: null,
      cells: cells({ total: [null, inr('240000.0000')] }), shares: { amazon: '0.6667' } },
  ],
  fx_rates: [{ id: 7, base: 'GBP', quote: 'INR', rate: '109.0909090909', date: '2026-12-15', source: 'manual' }],
  eliminations: [{ invoice_id: 'inv-3', invoice_ref: 'B2B/26-27/0003', day: '2026-12-05', seller_entity: 'India SYNTH',
    buyer_entity: 'UK SYNTH', amount: inr('40000.0000') }],
  unrealised,
  unmatched: [{ invoice_id: 'inv-9', invoice_ref: 'B2B/26-27/0009', seller_entity: 'India SYNTH', buyer_entity: 'UK SYNTH', amount: inr('5000.0000') }],
  flags, status: flags.length ? 'incomplete' : 'complete',
});

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => {
  void _url; void _init;
  return new Response(JSON.stringify(payload()), { status: 200 });
});
const onOpenCell = vi.fn();
const onOpenInvoice = vi.fn();

beforeEach(() => {
  flags = [];
  unrealised = { status: 'unknown', ic_sales: null, ic_cost: null, unsold_share: null, amount: null,
    detail: "Needs the buyer's intercompany purchases and closing stock." };
  fetchMock.mockClear(); onOpenCell.mockClear(); onOpenInvoice.mockClear();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function renderMix() {
  return render(<FilterContext.Provider value={{ filter: DEFAULT_FILTER, setFilter: () => undefined }}>
    <Mix workspace="ws-1" preview={false} onSessionExpired={() => undefined} onOpenCell={onOpenCell} onOpenInvoice={onOpenInvoice} />
  </FilterContext.Provider>);
}
const matrix = async () => { renderMix(); return within(await screen.findByRole('region', { name: 'Channel and entity matrix' })); };

describe('REQ-112', () => {
  it('renders entity rows, the elimination row and Consolidated with entity and reporting values', async () => {
    const m = await matrix();
    const rows = m.getAllByRole('row').slice(1).map(r => within(r).getByRole('rowheader').textContent);
    expect(rows).toEqual(['India SYNTHINR', 'UK SYNTHGBP', 'Intercompany eliminationIC', 'Consolidated']);
    const uk = m.getByRole('rowheader', { name: /UK SYNTH/ }).closest('tr')!;
    expect(uk.textContent).toContain('£550.00');
    expect(uk.textContent).toContain('₹60,000.00');
    const india = m.getByRole('rowheader', { name: /India SYNTH/ }).closest('tr')!;
    expect(india.textContent).toContain('₹2,20,000.00');
    expect(india.textContent).toContain('—'); // unknown cell, never 0
    const total = m.getByRole('rowheader', { name: 'Consolidated' }).closest('tr')!;
    expect(total.textContent).toContain('₹2,40,000.00');
    expect(fetchMock.mock.calls[0][0]).toContain('/api/v1/profit/mix?');
    expect(fetchMock.mock.calls[0][0]).toContain('fx=ledger');
    expect(fetchMock.mock.calls[0][0]).toContain('basis=compat');
  });

  it('channel shares render as a bar with a data-table alternative', async () => {
    await matrix();
    const shares = within(screen.getByRole('region', { name: 'Channel share by entity' }));
    const india = shares.getByRole('rowheader', { name: 'India SYNTH' }).closest('tr')!;
    expect(india.textContent).toContain('45.4%'); // HALF_EVEN of 45.45
    expect(india.textContent).toContain('—');
    expect(shares.queryByText('Intercompany elimination')).toBeNull();
    const seg = document.querySelector('[data-segment="0"]') as HTMLElement;
    expect(seg.style.width).toBe('45.5%');
  });

  it('FX presentation toggle re-requests with fx=period_end; basis toggle with basis=cm', async () => {
    await matrix();
    fireEvent.click(screen.getByRole('button', { name: 'Period-end rate (compat)' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('fx=period_end'))).toBe(true));
    fireEvent.click(screen.getByRole('button', { name: 'Net sales' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('basis=cm'))).toBe(true));
  });

  it('FX_MISSING shows the withheld-totals banner', async () => {
    flags = ['FX_MISSING'];
    await matrix();
    expect(screen.getByRole('alert').textContent).toContain('consolidated totals');
    expect(screen.getByRole('alert').textContent).toContain('withheld');
  });

  it('a cell opens the Business overview for that entity and channel', async () => {
    const m = await matrix();
    fireEvent.click(m.getByRole('button', { name: /open UK SYNTH · Amazon/ }));
    expect(onOpenCell).toHaveBeenCalledWith('e-uk', 'amazon');
    fireEvent.click(m.getByRole('button', { name: /open Consolidated · Total/ }));
    expect(onOpenCell).toHaveBeenLastCalledWith('consolidated', '');
  });

  it('passes axe in light and dark themes', async () => {
    for (const theme of ['light', 'dark']) {
      document.documentElement.dataset.theme = theme;
      const { container } = renderMix();
      await screen.findByRole('region', { name: 'Channel and entity matrix' });
      const results = await axe.run(container);
      expect(results.violations.map(v => `${v.id}: ${v.help}`), theme).toEqual([]);
      cleanup();
    }
    delete document.documentElement.dataset.theme;
  });

  it('preview mode makes no API calls', () => {
    render(<Mix workspace="" preview onSessionExpired={() => undefined} onOpenCell={onOpenCell} onOpenInvoice={onOpenInvoice} />);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('REQ-181', () => {
  it('the elimination row is announced with "minus" from the signed server amount', async () => {
    renderMix();
    expect((await screen.findAllByLabelText('Intercompany elimination, minus ₹40,000.00')).length).toBe(2); // matrix + mobile card
    expect(screen.getByLabelText('Intercompany elimination, B2B intercompany, minus ₹40,000.00').textContent).toBe('-₹40,000.00');
  });

  it('lists elimination entries that open the invoice, unmatched items with an alert icon', async () => {
    await matrix();
    const elim = within(screen.getByRole('region', { name: 'Elimination entries' }));
    expect(elim.getByText('India SYNTH → UK SYNTH', { exact: false })).toBeDefined();
    fireEvent.click(elim.getByRole('button', { name: /B2B\/26-27\/0003/ }));
    expect(onOpenInvoice).toHaveBeenCalledWith('inv-3');
    const unmatched = screen.getByRole('region', { name: 'Unmatched intercompany items' });
    expect(unmatched.querySelector('li svg')).not.toBeNull();
    expect(unmatched.textContent).toContain('Unmatched: B2B/26-27/0009');
  });

  it('unknown unrealised profit shows the detail text and never 0', async () => {
    await matrix();
    const card = screen.getByRole('region', { name: 'Unrealised profit in closing stock' });
    expect(card.textContent).toContain("Needs the buyer's intercompany purchases and closing stock.");
    expect(card.textContent).not.toMatch(/0\.00|₹0/);
  });

  it('computed unrealised profit shows sales, cost, unsold share and amount', async () => {
    unrealised = { status: 'computed', ic_sales: inr('40000.0000'), ic_cost: inr('25000.0000'), unsold_share: '0.2500',
      amount: inr('3750.0000'), detail: '' };
    await matrix();
    const card = screen.getByRole('region', { name: 'Unrealised profit in closing stock' });
    expect(card.textContent).toContain('₹3,750.00');
    expect(card.textContent).toContain('25.0%');
  });
});
