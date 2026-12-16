import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, describe, expect, it } from 'vitest';
import { ROUTES, type ScreenId } from '../routes';
import { SCREEN_CONTRACTS } from '../screenContracts.generated';
import { searchScreens } from './CommandPalette';
import { DEFAULT_FILTER, filterQuery, parseFilter } from '../utils/reportFilter';
import { matchRoute, moduleTag, NAV_GROUPS, pathFor, SEARCHABLE, TAB_GROUPS } from '../config/nav';
import { Shell } from './Shell';

afterEach(cleanup);

interface Register {
  screens: { id: string; scope: string }[];
  features: { id: string; disposition: string; screens: string; calcs: string }[];
  requirements: { id: string; feature: string; priority: string }[];
}
const register = JSON.parse(
  readFileSync(join(process.cwd(), '..', 'engineering', 'scope_register.json'), 'utf8'),
) as Register;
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

  it('search matches every word against id, title and register name', () => {
    expect(searchScreens('cogs')).toContain('SCR-021');
    expect(searchScreens('scr-124')).toEqual(['SCR-124']);
    expect(searchScreens('m13 collections')).toContain('SCR-125');
    expect(searchScreens('zzzz')).toEqual([]);
  });
});

describe('screen contracts are generated from the register', () => {
  it('match an independent recomputation of features and MUST requirements', () => {
    const inScope = register.screens.filter(s => s.scope === 'IN').map(s => s.id).sort();
    expect(Object.keys(SCREEN_CONTRACTS).sort()).toEqual(inScope);
    for (const id of inScope) {
      const features = register.features
        .filter(f => ['IN', 'CONDITIONAL'].includes(f.disposition) && f.screens.split(',').includes(id))
        .map(f => f.id).sort();
      const reqs = register.requirements
        .filter(r => r.priority === 'MUST' && features.includes(r.feature)).map(r => r.id).sort();
      const contract = SCREEN_CONTRACTS[id as ScreenId];
      expect(contract.features, id).toEqual(features);
      expect(contract.reqs, id).toEqual(reqs);
    }
  });
});

describe('report filter lives in the URL query', () => {
  it('round-trips and omits defaults', () => {
    const filter = { ...DEFAULT_FILTER, entity: 'e1', channel: 'shopify', period: 'custom', from: '2026-10-01', to: '2026-10-12' };
    expect(parseFilter(filterQuery(filter))).toEqual(filter);
    expect(filterQuery(DEFAULT_FILTER)).toBe('');
  });

  it('falls back to defaults for unknown periods and incomplete custom ranges', () => {
    expect(parseFilter('?period=forever').period).toBe('mtd');
    expect(parseFilter('?period=custom&from=2026-10-01')).toMatchObject({ period: 'mtd', from: '', to: '' });
    expect(parseFilter('?period=mtd&from=2026-10-01')).toMatchObject({ from: '', to: '' });
  });
});

function renderShell(id: ScreenId) {
  return render(<Shell screen={id} filter={DEFAULT_FILTER} setFilter={() => undefined} go={() => undefined}
    workspace="" workspaceName="SYNTH Workspace" preview theme={null} onSwitchWorkspace={() => undefined}
    onMyAccess={() => undefined} onLogout={() => undefined} signingOut={false}
    onSessionExpired={() => undefined}><p>page body</p></Shell>);
}

describe('shell rendering', () => {
  it('shows breadcrumb, title, related tabs, filters and the screen contract', () => {
    renderShell('SCR-021');
    expect(screen.getByRole('heading', { level: 1, name: 'COGS batches' })).toBeDefined();
    expect(screen.getByRole('tab', { name: 'COGS batches', selected: true })).toBeDefined();
    expect(screen.getByRole('button', { name: /Products & COGS/ }).getAttribute('aria-current')).toBe('page');
    expect(screen.queryByLabelText('Report filters')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Screen contract/ }));
    expect(screen.getByText(SCREEN_CONTRACTS['SCR-021'].features.join(', '))).toBeDefined();
  });

  it('reporting screens get the store, period and currency filters', () => {
    renderShell('SCR-013');
    expect(screen.getByLabelText('Report filters')).toBeDefined();
    expect(screen.getByLabelText('Reporting period')).toBeDefined();
  });

  for (const theme of ['light', 'dark'] as const) {
    it(`passes axe in ${theme} theme`, async () => {
      document.documentElement.dataset.theme = theme;
      const { container } = renderShell('SCR-120');
      const results = await axe.run(container);
      expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
      delete document.documentElement.dataset.theme;
    });
  }
});
