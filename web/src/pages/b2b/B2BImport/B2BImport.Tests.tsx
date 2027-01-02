import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { B2BImport } from '.';

let importReply: object = {};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const method = init?.method ?? 'GET';
  if (method === 'POST' && (u.endsWith('/b2b/import') || u.endsWith('/b2b/price-lists/import'))) return new Response(JSON.stringify(importReply), { status: 200 });
  if (method !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/price-lists/import') ? { items: [{ id: 'h1', file_name: 'prices.csv', row_count: 4, documents: 4, created_at: '2026-12-17T10:00:00+05:30' }], template: 'list_code,...' }
    : u.includes('/b2b/import') ? { items: [], template: 'invoice_key,...' }
    : u.includes('/b2b/lookups') ? { entities: [{ id: 'e-in', name: 'Rama Pure Water India (SYNTH)', b2b_store_id: 's1', tax_regime: 'GST_SELLER', b2b_currency: 'INR', b2b_timezone: 'Asia/Kolkata' },
      { id: 'e-uk', name: 'UK (SYNTH)', b2b_store_id: 's2', tax_regime: 'VAT_SELLER', b2b_currency: 'GBP', b2b_timezone: 'Europe/London' }],
      warehouses: [{ id: 'w1', code: 'WH-IN-FACTORY', name: 'Factory' }, { id: 'w2', code: 'UK-WH', name: 'UK warehouse' }] } : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, canApprove: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))]);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);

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
    expect(writes()[2][1]).not.toHaveProperty('warehouse_code');  // a GST entity: template only, no sheet defaults
    expect(writes()[2][1]).not.toHaveProperty('tax_code');
    expect(writes()[2][1].legal_entity_id).toBe('e-in');  // codes are unique per entity, so the entity always goes along
    await noViolations(container);
  });

  it('REQ-109 CC-002: a VAT entity sends the entity, warehouse and tax code with a dealer sheet, and re-validates when they change', async () => {
    const { container } = render(<B2BImport {...props} />);
    await screen.findByRole('option', { name: 'UK (SYNTH)' });
    expect(screen.queryByRole('combobox', { name: 'Warehouse (dealer sheet)' })).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: 'Selling entity' }), { target: { value: 'e-uk' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Warehouse (dealer sheet)' }), { target: { value: 'UK-WH' } });
    expect(screen.getByRole('textbox', { name: 'Tax code (dealer sheet)' })).toHaveProperty('value', 'STD');
    fireEvent.change(screen.getByRole('textbox', { name: 'CSV content' }), { target: { value: 'Dealer Name,Invioce Number,Date,Month,SKU,Category,Selling Price,Quantity,Total,Currency,Month\nSYNTH Dealer Ltd,SYN/2026-27/01,7/10/2026,26-Oct,PKC2,Carbon,21.9,330,7227,GBP,Oct' } });
    importReply = { rows: 1, documents: 1, errors: [], duplicates: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Create drafts' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getByRole('textbox', { name: 'Tax code (dealer sheet)' }), { target: { value: 'zero' } });
    expect((screen.getByRole('button', { name: 'Create drafts' }) as HTMLButtonElement).disabled).toBe(true);  // validated with STD
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Create drafts' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Create drafts' }));
    await waitFor(() => expect(writes()).toHaveLength(3));
    expect(writes().map(([, b]) => [b.mode, b.legal_entity_id, b.warehouse_code, b.tax_code])).toEqual([
      ['validate_only', 'e-uk', 'UK-WH', 'STD'], ['validate_only', 'e-uk', 'UK-WH', 'ZERO'], ['commit', 'e-uk', 'UK-WH', 'ZERO']]);
    await noViolations(container);
  });

  it('REQ-106 imports price lists for the chosen selling entity after a clean validation', async () => {
    const { container } = render(<B2BImport {...props} />);
    fireEvent.change(screen.getByRole('combobox', { name: 'What to import' }), { target: { value: 'prices' } });
    expect(await screen.findByRole('option', { name: 'UK (SYNTH)' })).toBeDefined();
    expect(await screen.findByRole('rowheader', { name: 'prices.csv' })).toBeDefined();
    expect(screen.getByRole('columnheader', { name: 'Prices' })).toBeDefined();
    fireEvent.change(screen.getByRole('textbox', { name: 'CSV content' }), { target: { value: 'list_code,...\nPL-DIST,...' } });
    importReply = { rows: 1, valid_rows: 0, lists_created: 0, replaced: 0, errors: [{ row: 2, field: 'tax_inclusive', code: 'TAX_INCLUSIVE_REJECTED', message: 'B2B list prices are ex-GST.' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await screen.findByText('B2B list prices are ex-GST.');
    expect((screen.getByRole('button', { name: 'Import prices' }) as HTMLButtonElement).disabled).toBe(true);
    importReply = { rows: 1, valid_rows: 1, lists_created: 0, replaced: 1, errors: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await screen.findByText('1 rows · 1 valid prices · 0 new lists · 1 prices replaced · 0 errors');
    fireEvent.change(screen.getByRole('combobox', { name: 'Selling entity' }), { target: { value: 'e-uk' } });
    expect((screen.getByRole('button', { name: 'Import prices' }) as HTMLButtonElement).disabled).toBe(true);  // validated for another entity
    fireEvent.click(screen.getByRole('button', { name: 'Validate rows' }));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Import prices' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Import prices' }));
    await waitFor(() => expect(writes()).toHaveLength(4));
    expect(writes().map(([u, b]) => [u, b.mode, b.legal_entity_id])).toEqual([
      ['/api/v1/b2b/price-lists/import', 'validate_only', 'e-in'],
      ['/api/v1/b2b/price-lists/import', 'validate_only', 'e-in'],
      ['/api/v1/b2b/price-lists/import', 'validate_only', 'e-uk'],
      ['/api/v1/b2b/price-lists/import', 'commit', 'e-uk'],
    ]);
    await noViolations(container);
  });
});
