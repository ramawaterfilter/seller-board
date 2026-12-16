import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { B2BImport } from '.';

let importReply: object = {};
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  const method = init?.method ?? 'GET';
  if (method === 'POST' && u.endsWith('/b2b/import')) return new Response(JSON.stringify(importReply), { status: 200 });
  if (method !== 'GET') return new Response(JSON.stringify({ id: 'new', revision: 1 }), { status: 201 });
  const body = u.includes('/b2b/import') ? { items: [], template: 'invoice_key,...' } : {};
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
    await noViolations(container);
  });
});
