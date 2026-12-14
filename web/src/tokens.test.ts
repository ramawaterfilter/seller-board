import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// npm test runs from web/; tokens live in web/src/design.
const srcDir = join(process.cwd(), 'src');

function tokenBlocks(css: string): Map<string, Set<string>> {
  const blocks = new Map<string, Set<string>>();
  let selector = '';
  let names: Set<string> | null = null;
  for (const raw of css.split('\n')) {
    const line = raw.trim();
    if (line.startsWith('/*') || line.startsWith('*') || line.startsWith('*/')) continue;
    if (names === null) {
      if (line.endsWith('{')) {
        selector += line.slice(0, -1).trim();
        names = new Set();
      } else {
        selector += line;
      }
      continue;
    }
    if (line === '}') {
      if (selector.includes('data-theme="dark"') || selector === ':root') blocks.set('dark', names);
      else if (selector.includes('data-theme="light"')) blocks.set('light', names);
      else if (selector.includes('data-theme="rama"')) blocks.set('rama', names);
      selector = '';
      names = null;
      continue;
    }
    const match = /^--[\w-]+\s*:/.exec(line);
    if (match) names.add(line.split(':')[0].trim().replace(/^--/, ''));
  }
  return blocks;
}

function read(path: string): string {
  return readFileSync(join(srcDir, path), 'utf8');
}

const REQUIRED = [
  'bg', 'surface', 'surface-alt', 'sidebar', 'text', 'muted', 'border', 'border-strong',
  'accent', 'accent-soft', 'button-bg', 'button-text', 'warning', 'warning-bg',
  'danger', 'danger-bg', 'success', 'success-bg', 'info', 'info-bg', 'overlay',
  'shadow', 'shadow-sm', 'focus', 'radius', 'font-sans', 'font-mono',
  'fs-xs', 'fs-sm', 'fs-md', 'fs-lg', 'fs-xl',
  'space-1', 'space-2', 'space-3', 'space-4', 'space-5', 'space-6',
  'chart-1', 'chart-2', 'chart-3', 'chart-4', 'chart-5',
  'tile-today', 'tile-yesterday', 'tile-mtd', 'tile-forecast', 'tile-lastmonth', 'tile-text',
];

function walkCss(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) return walkCss(full);
    return entry.name.endsWith('.css') ? [full] : [];
  });
}

describe('design tokens (WP-02)', () => {
  const tokens = tokenBlocks(read('design/tokens.css'));
  const rama = tokenBlocks(read('design/themes/rama.css'));

  it('parity-dark, parity-light and rama define the same token set', () => {
    const dark = tokens.get('dark');
    const light = tokens.get('light');
    const ramaTokens = rama.get('rama');
    expect(dark?.size).toBeGreaterThan(30);
    expect(light).toBeDefined();
    expect(ramaTokens).toBeDefined();
    expect(new Set(light)).toEqual(new Set(dark));
    expect(new Set(ramaTokens)).toEqual(new Set(dark));
  });

  it('every required token exists in the dark set', () => {
    const dark = tokens.get('dark') ?? new Set<string>();
    for (const token of REQUIRED) expect(dark.has(token), `missing --${token}`).toBe(true);
  });

  it('no raw colour literals outside web/src/design/', () => {
    const offenders: string[] = [];
    for (const file of walkCss(srcDir)) {
      if (file.replace(/\\/g, '/').includes('src/design/')) continue;
      const css = readFileSync(file, 'utf8');
      const patterns = [/#[0-9a-fA-F]{3,8}\b/, /\brgba?\(/, /\bhsla?\(/, /\boklch\(/];
      if (patterns.some(pattern => pattern.test(css))) offenders.push(file);
    }
    expect(offenders).toEqual([]);
  });
});
