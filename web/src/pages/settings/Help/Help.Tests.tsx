import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Help } from '.';

const CALCS = { register_version: 'v0.3 rev 2', items: [
  { id: 'CALC-014', name: 'Margins (gross & net; denominator setting)', formula: 'margin = Σ profit / Σ sales', golden_vectors: ['GV-017'] },
  { id: 'CALC-015', name: 'ROI', formula: 'roi = Σ net_profit / Σ cogs', golden_vectors: [] }] };

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url);
  const body = u.includes('/help/calculations') ? CALCS : {};
  return new Response(JSON.stringify(body), { status: 200 });
});
beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = ''; });
const props = { workspace: 'ws', csrf: 'csrf-1', grants: [], preview: false, onSessionExpired: () => undefined };
const clean = async (el: Element) => expect((await axe.run(el)).violations.map(v => v.id)).toEqual([]);

describe('REQ-155 help (SCR-116)', () => {
  it('lists CALC-014 with its formula in code and filters by search', async () => {
    const { container } = render(<Help {...props} />);
    const article = (await screen.findByRole('heading', { name: 'CALC-014 · Margins (gross & net; denominator setting)' })).closest('article')!;
    expect(article.id).toBe('CALC-014');
    expect(article.querySelector('code')?.textContent).toBe('margin = Σ profit / Σ sales');
    expect(within(article).getByText(/GV-017/)).toBeDefined();
    expect(screen.getByText('Margin')).toBeDefined();
    await clean(container);
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search help' }), { target: { value: 'roi' } });
    expect(screen.queryByRole('heading', { name: /CALC-014/ })).toBeNull();
    expect(screen.getByRole('heading', { name: 'CALC-015 · ROI' })).toBeDefined();
    expect(screen.queryByText('Margin')).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: 'Category' }), { target: { value: 'terms' } });
    expect(screen.queryByRole('heading', { name: /CALC-015/ })).toBeNull();
    expect(screen.getByText('ROI')).toBeDefined();
  });

  it('focuses the article named by #CALC-014', async () => {
    window.location.hash = '#CALC-014';
    render(<Help {...props} />);
    const heading = await screen.findByRole('heading', { name: /CALC-014/ });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });
});
