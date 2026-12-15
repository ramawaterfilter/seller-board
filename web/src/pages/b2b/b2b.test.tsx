import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Customers, InvoiceEntry } from './B2B';
import { Invoices } from './Invoices';
import { B2BImport, TaxMasters } from './Masters';

const ME = 'u-maker';
const LOOKUPS = { user_id: ME, entities: [{ id: 'e-in', name: 'Rama Pure Water India (SYNTH)', country: 'IN', state_code: '33', b2b_store_id: 's1' }],
  states: [{ code: '33', name: 'Tamil Nadu' }, { code: '29', name: 'Karnataka' }], territories: [{ id: 't1', legal_entity_id: 'e-in', code: 'SOUTH', name: 'South' }],
  salespeople: [], warehouses: [{ id: 'w1', code: 'WH-IN-FACTORY', name: 'Factory' }], variants: [{ id: 'v1', sku: 'SKU-GF-17L', title: 'Gravity Filter' }],
  series: [{ id: 'ds1', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'invoice', prefix: 'B2B/26-27/', pad_width: 4, next_no: 3, numbering_mode: 'internal' },
    { id: 'ds2', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'credit_note', prefix: '', pad_width: 4, next_no: 1, numbering_mode: 'external' }] };
const CUSTOMERS = { unmasked: false, items: [{ id: 'c1', legal_entity_id: 'e-in', entity: 'India', customer_code: 'C-001', legal_name: 'Distributor 0001',
  customer_type: 'distributor', gst_registration_type: 'regular', gstin: '33•••••••••••ZQ', state_code: '33', place_of_supply_default: '33',
  credit_terms_days: 30, credit_limit: '50000.0000', territory: 'South', salesperson: null, posted_invoices: 1, billed_net: '21240.0000',
  last_invoice: '2026-10-05', status: 'active', revision: 1 }] };
const row = (id: string, status: string, maker: string) => ({ id, doc_no: status === 'posted' ? 'B2B/26-27/0001' : null, doc_date: '2026-10-05', status,
  supply_type: 'intra_state', place_of_supply: '33', taxable_total: '18000.0000', cgst_total: '1620.0000', sgst_total: '1620.0000',
  igst_total: '0.0000', grand_total: '21240.0000', dedup_status: 'clear', external_ref: null, revision: 2, source: 'manual',
  customer: 'Distributor 0001', customer_code: 'C-001', maker: 'SYNTH maker', checker: null, maker_id: maker, entity: 'India' });
const INVOICES = { user_id: ME, items: [row('i1', 'draft', ME), row('i2', 'approved', 'u-other'), row('i3', 'posted', 'u-other')], credit_notes: [] };
const detail = (id: string) => ({ ...INVOICES.items.find(i => i.id === id), legal_entity_id: 'e-in', fy: '2026-27', irn: null, ewb_no: null,
  rate_missing: false, freight_taxable: '0.0000', credit_notes: [], dedup_checks: [], lines: [{ id: `${id}-l1`, line_no: 1, sku: 'SKU-GF-17L', hsn: '842121',
    qty: '10.0000', list_price: '1000.0000', disc_pct: '0.100000', taxable: '8526.3200', gst_rate: '0.180000', cgst: '767.3700', sgst: '767.3700',
    igst: '0.0000', warehouse: 'WH-IN-FACTORY', foc: false, credited_qty: '0', credited_taxable: '0' }] });
const MASTERS = { user_id: ME, settings: [{ legal_entity_id: 'e-in', name: 'India', country: 'IN', state_code: '33', gstin: null, aato_cr: null,
  udyam_registered: null, ewb_threshold: '50000.0000', revision: 1 }], luts: [], series: LOOKUPS.series,
  rates: [{ id: 'r1', hsn_code: '8421', description: null, gst_rate: '0.180000', effective_from: '2026-01-01', effective_to: null, source_note: 'SYNTH',
    maker_id: 'u-other', checker_id: null, maker: 'Other', checker: null, revision: 1 },
  { id: 'r2', hsn_code: '842199', description: null, gst_rate: '0.120000', effective_from: '2026-01-01', effective_to: null, source_note: 'Mine',
    maker_id: ME, checker_id: null, maker: 'Me', checker: null, revision: 1 }] };
let importReply: object = {};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const method = init?.method ?? 'GET';
  if (method === 'POST' && u.endsWith('/b2b/import')) return new Response(JSON.stringify(importReply), { status: 200 });
  if (method !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: method === 'POST' ? 201 : 200 });
  const detailId = /\/b2b\/invoices\/(i\d)$/.exec(u)?.[1];
  const body = detailId ? detail(detailId) : u.includes('/b2b/lookups') ? LOOKUPS : u.includes('/b2b/customers') ? CUSTOMERS
    : u.includes('/b2b/invoices') ? INVOICES : u.includes('/tax/masters') ? MASTERS : u.includes('/tax/compliance-flags') ? { items: [] }
      : u.includes('/b2b/import') ? { items: [], template: 'invoice_key,...' } : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = (method = 'POST') => fetchMock.mock.calls.filter(([, i]) => i?.method === method).map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-106 B2B customers (SCR-122)', () => {
  it('lists masked GSTINs and adds a customer with the entity and state', async () => {
    const { container } = render(<Customers {...props} />);
    await screen.findByRole('rowheader', { name: /Distributor 0001/ });
    expect(screen.getByText('GSTIN and PAN masked (needs tax identifier access)')).toBeDefined();
    fireEvent.change(screen.getByRole('textbox', { name: 'Code' }), { target: { value: 'c-010' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Legal name' }), { target: { value: 'Dealer 0010' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'GST registration' }), { target: { value: 'unregistered' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add customer' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0][1]).toMatchObject({ legal_entity_id: 'e-in', customer_code: 'C-010', gstin: null, gst_registration_type: 'unregistered' });
    await noViolations(container);
  });
});

describe('REQ-107 invoice entry (SCR-123)', () => {
  it('saves a draft with decimal-string lines and the discount as a fraction', async () => {
    const saved = vi.fn();
    const { container } = render(<InvoiceEntry {...props} onSaved={saved} />);
    await screen.findByRole('option', { name: /Distributor 0001/ });
    await screen.findByRole('option', { name: /SKU-GF-17L/ });
    fireEvent.change(screen.getByRole('combobox', { name: 'Customer' }), { target: { value: 'c1' } });
    fireEvent.change(screen.getByLabelText('Invoice date'), { target: { value: '2026-10-05' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Product' }), { target: { value: 'v1' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'HSN' }), { target: { value: '842121' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Qty' }), { target: { value: '10' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'List price' }), { target: { value: '1000' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Discount %' }), { target: { value: '12.5' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse' }), { target: { value: 'w1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith('new'));
    const [, body] = writes()[0];
    expect(body.lines[0]).toEqual({ variant_id: 'v1', hsn: '842121', qty: '10', list_price: '1000', disc_pct: '0.125', warehouse_id: 'w1', foc: false });
    expect(body).toMatchObject({ customer_id: 'c1', doc_date: '2026-10-05', place_of_supply: null, external_ref: null });
    await noViolations(container);
  });
});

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

  it('drafts a credit note from a posted invoice', async () => {
    render(<Invoices {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'B2B/26-27/0001' }));
    fireEvent.change(await screen.findByRole('textbox', { name: 'Credit quantity for line 1' }), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Credit note date'), { target: { value: '2026-10-20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Draft credit note' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toEqual(['/api/v1/b2b/credit-notes', { invoice_id: 'i3', doc_date: '2026-10-20', reason: 'sales_return', lines: [{ invoice_line_id: 'i3-l1', qty: '2' }] }]);
  });
});

describe('REQ-109 import (SCR-126)', () => {
  it('only creates drafts after a clean validation of the same content', async () => {
    const { container } = render(<B2BImport {...props} />);
    const box = screen.getByRole('textbox', { name: 'CSV content' });
    fireEvent.change(box, { target: { value: 'invoice_key,...\nA,C-001' } });
    expect((screen.getByRole('button', { name: 'Create drafts' }) as HTMLButtonElement).disabled).toBe(true);
    importReply = { rows: 1, documents: 1, errors: [{ row: 2, field: 'sku', code: 'UNKNOWN_SKU', message: 'No product with this SKU.' }], duplicates: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await screen.findByText('No product with this SKU.');
    expect((screen.getByRole('button', { name: 'Create drafts' }) as HTMLButtonElement).disabled).toBe(true);
    importReply = { rows: 1, documents: 1, errors: [], duplicates: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Create drafts' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Create drafts' }));
    await waitFor(() => expect(writes().map(([, b]) => b.mode)).toEqual(['validate_only', 'validate_only', 'commit']));
    await noViolations(container);
  });
});

describe('REQ-113 tax masters (SCR-128)', () => {
  it('lets a checker approve only rates someone else proposed', async () => {
    const { container } = render(<TaxMasters {...props} canTaxWrite canTaxApprove />);
    fireEvent.click(await screen.findByRole('button', { name: 'Approve rate for HSN 8421' }));
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/tax/hsn-rates/r1/approve', { revision: 1 }]));
    expect(screen.queryByRole('button', { name: 'Approve rate for HSN 842199' })).toBeNull();
    expect(screen.getByText('18.00%')).toBeDefined();
    await noViolations(container);
  });
});
