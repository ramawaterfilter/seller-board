import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Invoices } from '.';

const ME = 'u-maker';
const LOOKUPS = { user_id: ME, entities: [], states: [], territories: [], salespeople: [], warehouses: [], variants: [],
  series: [{ id: 'ds1', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'invoice', prefix: 'B2B/26-27/', pad_width: 4, next_no: 3, numbering_mode: 'internal' },
    { id: 'ds2', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'credit_note', prefix: '', pad_width: 4, next_no: 1, numbering_mode: 'external' },
    { id: 'ds3', legal_entity_id: 'e-gb', entity: 'UK', fy: '2026-27', doc_type: 'credit_note', prefix: 'SYNCN/', pad_width: 4, next_no: 1, numbering_mode: 'internal' }] };
const note = (id: string, entity: string) => ({ id, doc_no: null, doc_date: '2026-10-20', status: 'approved', reason: 'sales_return', grand_total: '30.0000',
  taxable_total: '25.0000', vat_total: entity === 'e-gb' ? '5.0000' : '0.0000', currency: entity === 'e-gb' ? 'GBP' : 'INR', revision: 2, maker_id: 'u-other',
  linked_invoice_id: 'i3', invoice_no: entity === 'e-gb' ? 'SYN/26-27/02' : 'B2B/26-27/0001', customer: 'Dealer', gst_deadline: null, legal_entity_id: entity });
const row = (id: string, status: string, maker: string) => ({ id, doc_no: status === 'posted' ? 'B2B/26-27/0001' : null, doc_date: '2026-10-05', status,
  supply_type: 'intra_state', place_of_supply: '33', taxable_total: '18000.0000', cgst_total: '1620.0000', sgst_total: '1620.0000',
  igst_total: '0.0000', vat_total: '0.0000', grand_total: '21240.0000', currency: 'INR', dedup_status: 'clear', external_ref: null, revision: 2, source: 'manual',
  customer: 'Distributor 0001', customer_code: 'C-001', maker: 'SYNTH maker', checker: null, maker_id: maker, entity: 'India' });
const INVOICES = { user_id: ME, items: [row('i1', 'draft', ME), row('i2', 'approved', 'u-other'), row('i3', 'posted', 'u-other'), row('i4', 'approved', ME),
  { ...row('i5', 'draft', 'u-other'), customer_code: 'C-005', discount_reason: 'SYNTH festival scheme' }], credit_notes: [note('n1', 'e-gb'), note('n2', 'e-in')] };
const detail = (id: string) => ({ ...INVOICES.items.find(i => i.id === id), legal_entity_id: 'e-in', fy: '2026-27', irn: null, ewb_no: null,
  rate_missing: false, freight_taxable: '0.0000', credit_notes: [], dedup_checks: [], lines: [{ id: `${id}-l1`, line_no: 1, sku: 'SKU-GF-17L', hsn: '842121',
    tax_code: null, qty: '10.0000', list_price: '1000.0000', disc_pct: '0.100000', taxable: '8526.3200', gst_rate: '0.180000', cgst: '767.3700', sgst: '767.3700',
    igst: '0.0000', vat: '0.0000', currency: 'INR', warehouse: 'WH-IN-FACTORY', foc: false, credited_qty: '0', credited_taxable: '0' }] });
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const method = init?.method ?? 'GET';
  if (method !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: method === 'POST' ? 201 : 200 });
  const detailId = /\/b2b\/invoices\/(i\d)$/.exec(u)?.[1];
  const body = detailId ? detail(detailId) : u.includes('/b2b/lookups') ? LOOKUPS : u.includes('/b2b/invoices') ? INVOICES : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = (method = 'POST') => fetchMock.mock.calls.filter(([, i]) => i?.method === method).map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-107 / REQ-108 / REQ-180 invoices (SCR-124)', () => {
  it('never offers approval to the maker; a checker approves and posts with the revision', async () => {
    const { container } = render(<Invoices {...props} />);
    fireEvent.click((await screen.findAllByRole('button', { name: 'Draft · C-001' }))[0]);
    await screen.findByText(/someone else approves it/);
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    fireEvent.click(screen.getAllByRole('button', { name: 'Draft · C-001' })[1]);
    fireEvent.click(await screen.findByRole('button', { name: 'Post invoice' }));
    await waitFor(() => expect(writes().some(([u]) => u.includes('/b2b/invoices/i2/post'))).toBe(true));
    expect(writes().find(([u]) => u.includes('/post'))![1]).toEqual({ revision: 2 });  // internal series: no number typed
    await noViolations(container);
  });

  it('lets the maker post once someone else approved it (spec §7.4)', async () => {
    render(<Invoices {...props} />);
    fireEvent.click((await screen.findAllByRole('button', { name: 'Draft · C-001' }))[2]);
    fireEvent.click(await screen.findByRole('button', { name: 'Post invoice' }));
    await waitFor(() => expect(writes().some(([u]) => u.includes('/b2b/invoices/i4/post'))).toBe(true));
  });

  it('REQ-106 shows the checker the maker\'s reason for a discount above the list maximum, next to Approve', async () => {
    const { container } = render(<Invoices {...props} />);
    expect(await screen.findByText('Discount above list maximum')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Draft · C-005' }));
    expect(await screen.findByText(/Maker's reason: SYNTH festival scheme/)).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(writes().some(([u]) => u.includes('/b2b/invoices/i5/approve'))).toBe(true));
    await noViolations(container);
  });

  it('posts a credit note with the number series of its own entity', async () => {
    const prompt = vi.spyOn(window, 'prompt').mockReturnValue('CN/26-27/01');
    render(<Invoices {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Post credit note for SYN/26-27/02' }));  // UK: internal series, no prompt
    await waitFor(() => expect(writes().some(([u]) => u.includes('/b2b/credit-notes/n1/post'))).toBe(true));
    expect(prompt).not.toHaveBeenCalled();
    expect(writes().find(([u]) => u.includes('/n1/post'))![1]).toEqual({ revision: 2 });
    fireEvent.click(screen.getByRole('button', { name: 'Post credit note for B2B/26-27/0001' }));  // India: external series, number asked
    await waitFor(() => expect(writes().some(([u]) => u.includes('/b2b/credit-notes/n2/post'))).toBe(true));
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(writes().find(([u]) => u.includes('/n2/post'))![1]).toEqual({ revision: 2, doc_no: 'CN/26-27/01' });
  });

  it('drafts a credit note from a posted invoice', async () => {
    render(<Invoices {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'B2B/26-27/0001' }));
    fireEvent.change(await screen.findByRole('textbox', { name: 'Credit quantity for line 1' }), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Credit note date'), { target: { value: '2026-10-20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Draft credit note' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toEqual(['/api/v1/b2b/credit-notes', { invoice_id: 'i3', doc_date: '2026-10-20', reason: 'sales_return', lines: [{ invoice_line_id: 'i3-l1', qty: '2' }] }]);
  });

  it('shows posted documents read-only to a viewer: no write or approval actions', async () => {
    render(<Invoices {...props} canWrite={false} canApprove={false} />);
    fireEvent.click(await screen.findByRole('button', { name: 'B2B/26-27/0001' }));
    await screen.findByText(/taxed at the main line's rate/);
    expect(screen.getByText(/Read only: changes on this screen need the B2B maker role/)).toBeDefined();
    expect(screen.queryByRole('button', { name: 'Draft credit note' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Cancel invoice' })).toBeNull();
  });
});
