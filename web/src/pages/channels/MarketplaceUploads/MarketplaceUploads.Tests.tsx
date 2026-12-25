import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MarketplaceUploads } from '.';

const batch = { id: 'b1b1b1b1-0000-0000-0000-000000000001', store_id: 's-am', store_name: 'Amazon IN (SYNTH)', channel: 'amazon', report_type: 'orders',
  file_name: 'orders-oct.csv', row_count: 12, status: 'committed', created_at: '2026-12-17T10:00:00+05:30', created_by: 'finance@example.test', fee_coverage: 'superseded' };
const listReply = {
  stores: [{ id: 's-am', name: 'Amazon IN (SYNTH)', channel: 'amazon', currency: 'INR', timezone: 'Asia/Kolkata' }, { id: 's-wm', name: 'Walmart US (SYNTH)', channel: 'walmart', currency: 'USD', timezone: 'America/Chicago' }],
  batches: [batch, { ...batch, id: 'b2b2b2b2-0000-0000-0000-000000000002', report_type: 'fees', file_name: 'fees-oct.csv', status: 'undone', fee_coverage: 'none' }],
  summary: { active_records: 12, unlinked_records: 3, last_import: '2026-12-17T10:00:00+05:30' },
};
const reconReply = { items: [{ store_name: 'Amazon IN (SYNTH)', channel: 'amazon', settlement_id: 'STL-001', date: '2026-12-15',
  deposit: { amount: '1000.0000', currency: 'INR' }, linked: { amount: '1000.0000', currency: 'INR' }, movement_count: 4,
  difference: { amount: '0.0000', currency: 'INR' }, state: 'balanced' }], unlinked_records: 3 };
let importReply: object = {};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const method = init?.method ?? 'GET';
  if (method === 'POST' && u.endsWith('/marketplace-uploads')) return new Response(JSON.stringify(importReply), { status: 200 });
  if (method === 'POST' && u.endsWith('/fee-coverage')) return new Response(JSON.stringify({ batch_id: batch.id, confirmed_at: '2026-12-18T10:00:00+05:30', fee_revision: 2 }), { status: 201 });
  if (method === 'POST' && u.endsWith('/undo')) return new Response(JSON.stringify({ ...batch, status: 'undone' }), { status: 200 });
  if (u.includes('/reconciliation')) return new Response(JSON.stringify(reconReply), { status: 200 });
  return new Response(JSON.stringify(listReply), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const props = { workspace: 'ws-1', preview: false, onSessionExpired: () => undefined, csrf: 'c', canWrite: true, isAdmin: true };
const writes = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([u, i]) => [String(u), JSON.parse(String(i?.body ?? '{}'))] as const);
const noViolations = async (el: Element) => expect((await axe.run(el)).violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
const fileInput = () => screen.getByLabelText(/UTF-8 CSV or TSV file/) as HTMLInputElement;
const pick = (file: { name: string; size: number; text: () => Promise<string> }) => fireEvent.change(fileInput(), { target: { files: [file] } });
const content = 'order_id,line_id,date\nO-1,1,2026-12-01\n';
const commitButton = () => screen.getByRole('button', { name: 'Commit validated rows' }) as HTMLButtonElement;

describe('REQ-186 marketplace uploads (SCR-138)', () => {
  it('renders the upload, history and reconciliation sections from the API', async () => {
    const { container } = render(<MarketplaceUploads {...props} />);
    expect(screen.getByRole('heading', { name: '1. Choose a report and upload' })).toBeDefined();
    expect(screen.getByRole('heading', { name: '3. Import history' })).toBeDefined();
    expect(screen.getByRole('heading', { name: '4. Settlement reconciliation' })).toBeDefined();
    expect(await screen.findByRole('option', { name: 'Amazon IN (SYNTH)' })).toBeDefined();
    expect(screen.queryByRole('option', { name: 'Walmart US (SYNTH)' })).toBeNull();  // filtered by marketplace
    expect(screen.getByText('orders-oct.csv')).toBeDefined();
    expect(screen.getByText('Fee coverage superseded')).toBeDefined();
    expect(screen.getByText('Retained for audit')).toBeDefined();
    expect(screen.getByText('Balanced linked movements')).toBeDefined();
    expect(screen.getByText('4 linked rows')).toBeDefined();
    expect(screen.getByText(/3 records have no settlement link/)).toBeDefined();
    expect(screen.getByText(/12 active source records/)).toBeDefined();
    expect(screen.queryByRole('heading', { name: '2. Review before import' })).toBeNull();
    await noViolations(container);
  });

  it('refuses an oversize file before any request', async () => {
    render(<MarketplaceUploads {...props} />);
    await screen.findByRole('option', { name: 'Amazon IN (SYNTH)' });
    pick({ name: 'big.csv', size: 4 * 1024 * 1024, text: async () => content });
    expect(await screen.findByText(/larger than 3 MB/)).toBeDefined();
    expect((screen.getByRole('button', { name: 'Validate file' }) as HTMLButtonElement).disabled).toBe(true);
    pick({ name: 'long.csv', size: 10, text: async () => 'a\n' + 'x\n'.repeat(5001) });
    expect(await screen.findByText(/more than 5,000 rows/)).toBeDefined();
    expect(writes()).toEqual([]);
  });

  it('validates with validate_only and commits only after a clean validation of the same content', async () => {
    const { container } = render(<MarketplaceUploads {...props} />);
    await screen.findByRole('option', { name: 'Amazon IN (SYNTH)' });
    pick({ name: 'orders.csv', size: content.length, text: async () => content });
    await waitFor(() => expect((screen.getByRole('button', { name: 'Validate file' }) as HTMLButtonElement).disabled).toBe(false));
    importReply = { rows: 1, new_count: 0, duplicate_count: 0, errors: [{ row: 2, field: 'date', code: 'IMPORT_INVALID', message: 'Date is not YYYY-MM-DD.' }],
      warnings: [], can_commit: false, batch_id: null, preview: [{ row: 2, reference: 'O-1', status: 'error', reason: 'Date is not YYYY-MM-DD.' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate file' }));
    expect(await screen.findByRole('heading', { name: '2. Review before import' })).toBeDefined();
    expect(writes()[0]).toEqual([expect.stringMatching(/\/marketplace-uploads$/),
      { mode: 'validate_only', store_id: 's-am', report_type: 'orders', file_name: 'orders.csv', content }]);
    expect(screen.getByText('1 errors')).toBeDefined();
    expect(commitButton().disabled).toBe(true);
    importReply = { rows: 1, new_count: 1, duplicate_count: 0, errors: [], warnings: ['Some rows have no settlement link.'], can_commit: true, batch_id: null,
      preview: [{ row: 2, reference: 'O-1', status: 'new', reason: '' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate file' }));
    await waitFor(() => expect(commitButton().disabled).toBe(false));
    expect(screen.getByText('Some rows have no settlement link.')).toBeDefined();
    fireEvent.change(screen.getByRole('combobox', { name: 'Report type' }), { target: { value: 'refunds' } });
    expect(screen.queryByRole('heading', { name: '2. Review before import' })).toBeNull();  // changed since validation
    fireEvent.change(screen.getByRole('combobox', { name: 'Report type' }), { target: { value: 'orders' } });
    fireEvent.click(screen.getByRole('button', { name: 'Validate file' }));
    await waitFor(() => expect(commitButton().disabled).toBe(false));
    importReply = { ...importReply, batch_id: 'b3' };
    fireEvent.click(commitButton());
    await waitFor(() => expect(writes().map(([, b]) => b.mode)).toEqual(['validate_only', 'validate_only', 'validate_only', 'commit']));
    await noViolations(container);
  });

  it('sends the Account value with an Amazon orders upload and resets the validation when it changes', async () => {
    render(<MarketplaceUploads {...props} />);
    await screen.findByRole('option', { name: 'Amazon IN (SYNTH)' });
    pick({ name: 'all-orders.csv', size: content.length, text: async () => content });
    await waitFor(() => expect((screen.getByRole('button', { name: 'Validate file' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getByRole('textbox', { name: /Account value/ }), { target: { value: ' PWF ' } });
    importReply = { rows: 4, new_count: 1, duplicate_count: 0, errors: [], warnings: ['Amazon All Orders report detected: 1 shipped lines imported.'], can_commit: true, batch_id: null,
      preview: [{ row: 2, reference: 'SYNTH-AMZ-001', status: 'new', reason: '' }] };
    fireEvent.click(screen.getByRole('button', { name: 'Validate file' }));
    await waitFor(() => expect(commitButton().disabled).toBe(false));
    expect(writes()[0][1]).toMatchObject({ mode: 'validate_only', report_type: 'orders', account: 'PWF' });
    fireEvent.change(screen.getByRole('textbox', { name: /Account value/ }), { target: { value: 'RPW' } });
    expect(screen.queryByRole('heading', { name: '2. Review before import' })).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: 'Report type' }), { target: { value: 'fees' } });
    expect(screen.queryByRole('textbox', { name: /Account value/ })).toBeNull();
  });

  it('hides Undo batch from non-administrators and posts the undo for administrators', async () => {
    const { unmount } = render(<MarketplaceUploads {...props} isAdmin={false} />);
    await screen.findByText('orders-oct.csv');
    expect(screen.queryByRole('button', { name: 'Undo batch' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Confirm fee coverage' })).toBeDefined();
    unmount();
    render(<MarketplaceUploads {...props} />);
    await screen.findByText('orders-oct.csv');
    fireEvent.click(screen.getByRole('button', { name: 'Undo batch' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm undo' }));
    await waitFor(() => expect(writes().map(([u]) => u)).toEqual([expect.stringMatching(new RegExp(`/batches/${batch.id}/undo$`))]));
  });

  it('posts the fee-coverage attestation with the note once acknowledged', async () => {
    render(<MarketplaceUploads {...props} />);
    await screen.findByText('orders-oct.csv');
    fireEvent.click(screen.getByRole('button', { name: 'Confirm fee coverage' }));
    const confirm = screen.getByRole('button', { name: 'Confirm coverage' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.change(screen.getByRole('textbox', { name: /Reconciliation note/ }), { target: { value: 'October statement checked line by line.' } });
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);
    await waitFor(() => expect(writes()).toEqual([[expect.stringMatching(new RegExp(`/batches/${batch.id}/fee-coverage$`)),
      { note: 'October statement checked line by line.', acknowledged: true }]]));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});
