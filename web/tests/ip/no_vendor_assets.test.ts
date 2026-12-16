import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/* WP-02 vendor-asset guard: no vendor name/assets in shipped code, icons only
   from lucide-react, no hand-rolled inline SVG (register original art in
   web/src/design/ASSETS.md first and extend the allow-list here). */

// npm test runs from web/.
const webDir = process.cwd();
const roots = ['src', 'public'].map(name => join(webDir, name));
const CODE = /\.(ts|tsx|css|html)$/;

// Files allowed to contain original SVG (each registered in web/src/design/ASSETS.md).
const SVG_ALLOWLIST: string[] = [
  'src/pages/profit/Chart/Chart.Layout.tsx', // data-driven chart marks, no artwork (ASSETS.md)
  'src/pages/profit/Trends/Parts/Sparkline/Sparkline.Component.tsx', // data-driven sparkline polyline, no artwork (ASSETS.md)
];

function walk(dir: string): string[] {
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return [];
  }
  return entries.flatMap(entry => {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) return walk(full);
    return CODE.test(entry.name) ? [full] : [];
  });
}

const files = roots.flatMap(walk);

describe('no vendor assets (web/tests/ip)', () => {
  it('scans shipped source files', () => {
    expect(files.length).toBeGreaterThan(10);
  });

  it('never mentions the vendor product name', () => {
    const hits = files.filter(file => /sellerboard/i.test(readFileSync(file, 'utf8')));
    expect(hits.map(file => relative(webDir, file))).toEqual([]);
  });

  it('imports icons only from lucide-react', () => {
    const banned = /from ['"](react-icons|@heroicons|@fortawesome|@mui\/icons-material|@radix-ui\/react-icons)/;
    const hits = files.filter(file => banned.test(readFileSync(file, 'utf8')));
    expect(hits.map(file => relative(webDir, file))).toEqual([]);
  });

  it('contains no hand-rolled inline SVG outside the allow-list', () => {
    const hits = files.filter(file =>
      /<svg[\s>]/i.test(readFileSync(file, 'utf8'))
      && !SVG_ALLOWLIST.includes(relative(webDir, file).replace(/\\/g, '/')));
    expect(hits.map(file => relative(webDir, file))).toEqual([]);
  });
});
