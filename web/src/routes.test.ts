import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { ROUTES, type ScreenId } from './routes';

interface RegisterScreen {
  id: string;
  name: string;
  route: string;
  domain: string;
  roles: string;
  scope: string;
}

// npm test runs from web/; the register is the read-only cross-WP source.
const register = JSON.parse(
  readFileSync(join(process.cwd(), '..', 'engineering', 'scope_register.json'), 'utf8'),
) as { screens: RegisterScreen[] };

describe('route atlas (WP-02)', () => {
  const screens = register.screens;
  const inScope = screens.filter(screen => screen.scope === 'IN');
  const omitted = screens.filter(screen => screen.scope !== 'IN');

  it('register holds 81 screens: 71 in scope, 10 omitted', () => {
    expect(screens).toHaveLength(81);
    expect(inScope).toHaveLength(71);
    expect(omitted).toHaveLength(10);
  });

  it('every in-scope screen has a route with path, roles and domain', () => {
    expect(Object.keys(ROUTES)).toHaveLength(inScope.length);
    for (const screen of inScope) {
      const entry = ROUTES[screen.id as ScreenId];
      expect(entry, `missing route for ${screen.id}`).toBeDefined();
      expect(entry?.path).toBe(screen.route);
      expect(entry?.roles).toEqual(screen.roles.split(',').map(role => role.trim()));
      expect(entry?.domain).toBe(screen.domain);
      expect(entry?.roles.length).toBeGreaterThan(0);
      expect(entry?.name).toBe(screen.name);
    }
  });

  it('no route exists for an omitted screen (P0: omitted scope has no route)', () => {
    const keys = Object.keys(ROUTES);
    for (const screen of omitted) {
      expect(keys, `omitted ${screen.id} must not have a route`).not.toContain(screen.id);
    }
  });

  it('route table contains no screens unknown to the register', () => {
    const known = new Set(screens.map(screen => screen.id));
    for (const key of Object.keys(ROUTES)) {
      expect(known.has(key), `unknown screen ${key} in ROUTES`).toBe(true);
    }
  });
});
