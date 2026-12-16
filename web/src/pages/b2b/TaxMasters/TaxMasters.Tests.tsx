import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TaxMasters } from '.';

const ME = 'u-maker';
const SERIES = [{ id: 'ds1', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'invoice', prefix: 'B2B/26-27/', pad_width: 4, next_no: 3, numbering_mode: 'internal' },
  { id: 'ds2', legal_entity_id: 'e-in', entity: 'India', fy: '2026-27', doc_type: 'credit_note', prefix: '', pad_width: 4, next_no: 1, numbering_mode: 'external' }];
const MASTERS = { user_id: ME, settings: [{ legal_entity_id: 'e-in', name: 'India', country: 'IN', state_code: '33', gstin: null, aato_cr: null,
  udyam_registered: null, ewb_threshold: '50000.0000', revision: 1 }], luts: [], series: SERIES,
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
});
