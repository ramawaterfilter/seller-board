import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ROUTES, type ScreenId } from '../../../routes';
import { matchRoute, moduleTag, NAV_GROUPS, pathFor, SEARCHABLE, TAB_GROUPS } from '../../../config/nav';
import { Sidebar } from '.';

afterEach(cleanup);

const register = JSON.parse(
  readFileSync(join(process.cwd(), '..', 'engineering', 'scope_register.json'), 'utf8'),
) as { screens: { id: string; scope: string }[] };
const omitted = register.screens.filter(s => s.scope !== 'IN').map(s => s.id);

describe('replica shell navigation (M1)', () => {
  const navScreens = NAV_GROUPS.flatMap(g => g.items.map(i => i.screen));

  it('nav and tab bars use in-scope register screens only, never omitted ones', () => {
    for (const id of [...navScreens, ...TAB_GROUPS.flat()]) {
      expect(ROUTES[id], id).toBeDefined();
      expect(omitted).not.toContain(id);
    }
    expect(new Set(navScreens).size).toBe(navScreens.length);
  });

  it('every routable screen round-trips through pathFor and matchRoute', () => {
    expect(SEARCHABLE.length).toBeGreaterThan(60);
    for (const id of SEARCHABLE) expect(matchRoute(pathFor(id))?.screen, id).toBe(id);
  });

  it('extracts route parameters and resolves aliases', () => {
    expect(matchRoute('/channels/walmart')).toEqual({ screen: 'SCR-090', params: { channel: 'walmart' } });
    expect(matchRoute('/products/abc/cogs')?.params).toEqual({ id: 'abc' });
    expect(matchRoute('/dashboard')?.screen).toBe('SCR-120');
    expect(matchRoute('/')?.screen).toBe('SCR-120');
    expect(matchRoute('/nope')).toBeNull();
  });

  it('popover and global entries are not separate pages', () => {
    for (const id of ['SCR-011', 'SCR-016', 'SCR-130'] as ScreenId[]) expect(SEARCHABLE).not.toContain(id);
  });

  it('module tags follow the register domain', () => {
    expect(moduleTag('SCR-001')).toBe('M01');
    expect(moduleTag('SCR-120')).toBe('M02');
    expect(moduleTag('SCR-124')).toBe('M13');
  });
});

describe('organisms/Sidebar', () => {
  it('marks the group screen current for a tab screen, navigates and opens search', () => {
    const go = vi.fn(), onSearch = vi.fn();
    render(<Sidebar screen="SCR-021" workspaceName="SYNTH Workspace" preview={false} go={go} onSearch={onSearch} />);
    expect(screen.getByRole('button', { name: 'Products & COGS' }).getAttribute('aria-current')).toBe('page');
    expect(screen.getByText('SYNTH Workspace')).toBeDefined();
    expect(screen.getByText('SHOPIFY & B2B')).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Profit & loss' }));
    expect(go).toHaveBeenCalledWith('SCR-013');
    fireEvent.click(screen.getByRole('button', { name: /All screens/ }));
    expect(onSearch).toHaveBeenCalledOnce();
  });
});
