import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TaxMasters } from '.';

const ME = 'u-maker';
const SERIES = [{ id: 'ds1', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'invoice', prefix: 'B2B/26-27/', pad_width: 4, next_no: 3, numbering_mode: 'internal' },
  { id: 'ds2', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'credit_note', prefix: '', pad_width: 4, next_no: 1, numbering_mode: 'external' }];
const MASTERS = { user_id: ME, settings: [{ legal_entity_id: 'e-in', name: 'India', country: 'IN', state_code: '33', gstin: null, aato_cr: null,
  udyam_registered: null, ewb_threshold: '50000.0000', revision: 1, tax_regime: 'GST_SELLER', vat_number: null },
  { legal_entity_id: 'e-gb', name: 'SYNTH Water UK', country: 'GB', state_code: null, gstin: null, aato_cr: null, udyam_registered: null,
    ewb_threshold: '50000.0000', revision: 2, tax_regime: 'VAT_SELLER', vat_number: 'GB SYNTH 123' }], luts: [], series: SERIES,
  vat_rates: [{ id: 'v1', legal_entity_id: 'e-gb', entity: 'SYNTH Water UK', code: 'STD', description: null, rate: '0.200000', effective_from: '2026-04-01',
    effective_to: null, source_note: 'SYNTH', maker_id: 'u-other', checker_id: null, maker: 'Other', checker: null, revision: 1 }],
  rates: [{ id: 'r1', hsn_code: '8421', description: null, gst_rate: '0.180000', effective_from: '2026-01-01', effective_to: null, source_note: 'SYNTH',
    maker_id: 'u-other', checker_id: null, maker: 'Other', checker: null, revision: 1 },
  { id: 'r2', hsn_code: '842199', description: null, gst_rate: '0.120000', effective_from: '2026-01-01', effective_to: null, source_note: 'Mine',
    maker_id: ME, checker_id: null, maker: 'Me', checker: null, revision: 1 }] };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if ((init?.method ?? 'GET') !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/tax/masters') ? MASTERS : u.includes('/tax/compliance-flags') ? { items: [] } : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

describe('REQ-113 tax masters (SCR-128)', () => {
  it('lets a checker approve only rates someone else proposed', async () => {
    const { container } = render(<TaxMasters {...props} canTaxWrite canTaxApprove />);
    fireEvent.click(await screen.findByRole('button', { name: 'Approve rate for HSN 8421' }));
    await waitFor(() => expect(writes()[0]).toEqual(['/api/v1/tax/hsn-rates/r1/approve', { revision: 1 }]));
    expect(screen.queryByRole('button', { name: 'Approve rate for HSN 842199' })).toBeNull();
    expect(screen.getByText('18.00%')).toBeDefined();
    await noViolations(container);
  });

  it('CC-002: shows every entity with its regime, hides GST fields for a VAT entity, proposes and approves VAT rates', async () => {
    const { container } = render(<TaxMasters {...props} canTaxWrite canTaxApprove />);
    const uk = await screen.findByRole('form', { name: 'Tax settings for SYNTH Water UK' });
    expect(within(uk).getByRole('combobox', { name: 'Tax regime' })).toHaveProperty('value', 'VAT_SELLER');
    expect(within(uk).getByRole('textbox', { name: 'VAT number' })).toHaveProperty('value', 'GB SYNTH 123');
    expect(within(uk).queryByRole('textbox', { name: 'GST state code' })).toBeNull();
    const india = screen.getByRole('form', { name: 'Tax settings for India' });
    expect(within(india).getByRole('textbox', { name: 'GST state code' })).toBeDefined();
    fireEvent.click(within(uk).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/tax/entity-settings/e-gb') && i?.method === 'PUT')).toBe(true));
    const put = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/tax/entity-settings/e-gb') && i?.method === 'PUT')!;
    expect(JSON.parse(String(put[1]?.body))).toMatchObject({ revision: 2, tax_regime: 'VAT_SELLER', vat_number: 'GB SYNTH 123', state_code: null, gstin: null });
    expect(screen.getByText('20.00%')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Approve VAT rate STD for SYNTH Water UK' }));
    await waitFor(() => expect(writes().some(([u]) => u === '/api/v1/tax/vat-rates/v1/approve')).toBe(true));
    const form = screen.getByRole('form', { name: 'Propose VAT rate' });
    fireEvent.change(within(form).getByRole('textbox', { name: 'Tax code' }), { target: { value: 'zero' } });
    fireEvent.change(within(form).getByRole('textbox', { name: 'VAT rate (0.20 = 20 %)' }), { target: { value: '0' } });
    fireEvent.change(within(form).getByLabelText('Effective from'), { target: { value: '2026-04-01' } });
    fireEvent.change(within(form).getByRole('textbox', { name: 'Source / note' }), { target: { value: 'SYNTH zero rate' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Propose VAT rate' }));
    await waitFor(() => expect(writes().some(([u]) => u === '/api/v1/tax/vat-rates')).toBe(true));
    expect(writes().find(([u]) => u === '/api/v1/tax/vat-rates')![1]).toEqual({ legal_entity_id: 'e-gb', code: 'ZERO', rate: '0', effective_from: '2026-04-01', source_note: 'SYNTH zero rate' });
    await noViolations(container);
  });
});
