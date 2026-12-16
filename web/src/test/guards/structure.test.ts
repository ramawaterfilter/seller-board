import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, posix, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/* Architecture guard (WEB_ARCHITECTURE_PLAN.md §3.2-3.4, web/docs/conventions.md).
   Ratchet: ALLOWED holds today's violation count per rule:file. A count above the
   allowance fails (new violation); a count below it fails too, so the fixer lowers or
   deletes the entry and the list only shrinks. Rules apply to non-test code in src/. */

const LAYERS = ['atoms', 'molecules', 'organisms', 'templates'] as const;
const CONTROL = /<(button|input|select|textarea|table)[\s>/]/g;
const STORAGE = /\b(localStorage|sessionStorage)\b/g;
const FETCH = /\bfetch\(/g;
const ARBITRARY_COLOUR = /-\[(#|rgb|hsl)/g;
const IMPORT = /(?:from|import)\s*\(?\s*['"]([^'"]+)['"]/g;
// Mechanical signs from web/docs/visual-quality.md (adapted from unslop, CC BY 4.0): looping
// motion, transition-all, hover scaling, gradients, heavy weights, uppercase / wide tracking,
// off-scale px values, emoji.
const SLOP = /(?<![\w-])(animate-(?:pulse|ping|bounce)|transition-all|hover:scale-[\w.]+|bg-(?:linear|radial|conic|gradient)-[\w-]+|font-(?:bold|extrabold|black)|uppercase|tracking-(?:wide|wider|widest)|[\w:-]+-\[-?\d+(?:\.\d+)?px\])(?![\w-])/g;
const EMOJI = /\p{Extended_Pictographic}/gu;

export type Rule =
  | 'raw-control-in-page' | 'page-imports-page' | 'fetch-outside-http'
  | 'storage-outside-storage' | 'layer-direction' | 'arbitrary-colour' | 'visual-slop';

// ponytail: comment stripping is line-based (block comments + whole-line //), so a
// trailing `// fetch(` after code still counts; good enough for a ratchet.
const code = (source: string) => source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
const count = (re: RegExp, text: string) => text.match(re)?.length ?? 0;

/** Resolve an import specifier to a src-relative posix path, or null for packages. */
function target(file: string, spec: string): string | null {
  if (spec.startsWith('@/')) return spec.slice(2);
  if (!spec.startsWith('.')) return null;
  return posix.normalize(posix.join(posix.dirname(file), spec));
}

const layerOf = (path: string) => LAYERS.findIndex(l => path.startsWith(`components/${l}/`));

/** Violations in one file, keyed by rule (file path is src-relative, posix). */
export function violationsIn(file: string, source: string): Partial<Record<Rule, number>> {
  const text = code(source);
  const out: Partial<Record<Rule, number>> = {};
  const add = (rule: Rule, n: number) => { if (n) out[rule] = (out[rule] ?? 0) + n; };
  const imports = [...text.matchAll(IMPORT)].map(m => target(file, m[1])).filter((t): t is string => t !== null);

  if (file.startsWith('pages/')) {
    add('raw-control-in-page', count(CONTROL, text));
    // A page may import its own folder (and Parts/ below it), never another page folder.
    const own = posix.dirname(file);
    add('page-imports-page', imports.filter(t => t.startsWith('pages/') && !`${posix.dirname(t)}/`.startsWith(`${own}/`)).length);
  }
  if (!file.startsWith('services/http/')) add('fetch-outside-http', count(FETCH, text));
  if (!file.startsWith('services/storage/')) add('storage-outside-storage', count(STORAGE, text));
  add('arbitrary-colour', count(ARBITRARY_COLOUR, text));
  if (file.endsWith('.tsx')) add('visual-slop', count(SLOP, text) + count(EMOJI, text));

  const layer = layerOf(file);
  if (layer >= 0) {
    add('layer-direction', imports.filter(t =>
      t.startsWith('pages/') || t.startsWith('services/') || layerOf(t) > layer).length);
  }
  return out;
}

/** Folder contract for atomic layers and screen folders (vacuous until they exist). */
export function folderProblems(srcDir: string): string[] {
  const problems: string[] = [];
  for (const layer of LAYERS) {
    const dir = join(srcDir, 'components', layer);
    if (!existsSync(dir)) continue;
    for (const name of readdirSync(dir)) {
      if (!statSync(join(dir, name)).isDirectory()) continue;
      for (const need of ['index.ts', `${name}.Component.tsx`]) {
        if (!existsSync(join(dir, name, need))) problems.push(`components/${layer}/${name}: missing ${need}`);
      }
    }
  }
  for (const file of walk(join(srcDir, 'pages')).filter(f => f.endsWith('.Layout.tsx'))) {
    const dir = dirname(file);
    const name = file.slice(dir.length + 1, -'.Layout.tsx'.length);
    const rel = relative(srcDir, dir).replaceAll('\\', '/');
    if (dir.split(/[\\/]/).pop() !== name) problems.push(`${rel}: ${name}.Layout.tsx must match its folder name`);
    if (!existsSync(join(dir, 'index.ts'))) problems.push(`${rel}: missing index.ts`);
  }
  return problems;
}

function walk(dir: string): string[] {
  if (!existsSync(dir)) return [];
  return readdirSync(dir, { withFileTypes: true }).flatMap(e =>
    e.isDirectory() ? walk(join(dir, e.name)) : [join(dir, e.name)]);
}

// Today's violations (2026-12-16). Lower or delete an entry when you fix it; never raise one.
const ALLOWED: Record<string, number> = {
  'fetch-outside-http:api.ts': 1,
  'storage-outside-storage:App.tsx': 2,
  'storage-outside-storage:components/DataQualityBar.tsx': 2,
  'raw-control-in-page:pages/AccountSettings.tsx': 29,
  'raw-control-in-page:pages/b2b/B2B.tsx': 39,
  'page-imports-page:pages/b2b/B2B.tsx': 2,
  'raw-control-in-page:pages/b2b/Collections.tsx': 30,
  'page-imports-page:pages/b2b/Collections.tsx': 2,
  'raw-control-in-page:pages/b2b/Invoices.tsx': 22,
  'page-imports-page:pages/b2b/Invoices.tsx': 2,
  'raw-control-in-page:pages/b2b/Masters.tsx': 38,
  'page-imports-page:pages/b2b/Masters.tsx': 2,
  'raw-control-in-page:pages/Channels.tsx': 11,
  'raw-control-in-page:pages/costs/CogsBatches.tsx': 12,
  'page-imports-page:pages/costs/CogsBatches.tsx': 1,
  'raw-control-in-page:pages/costs/CostTools.tsx': 32,
  'page-imports-page:pages/costs/CostTools.tsx': 2,
  'raw-control-in-page:pages/costs/Courier.tsx': 8,
  'page-imports-page:pages/costs/Courier.tsx': 1,
  'raw-control-in-page:pages/costs/Expenses.tsx': 17,
  'page-imports-page:pages/costs/Expenses.tsx': 1,
  'raw-control-in-page:pages/costs/FeeMapping.tsx': 3,
  'page-imports-page:pages/costs/FeeMapping.tsx': 1,
  'raw-control-in-page:pages/costs/Fulfilment.tsx': 42,
  'page-imports-page:pages/costs/Fulfilment.tsx': 1,
  'raw-control-in-page:pages/costs/Products.tsx': 4,
  'page-imports-page:pages/costs/Products.tsx': 1,
  'raw-control-in-page:pages/customers/Customers.tsx': 16,
  'page-imports-page:pages/customers/Customers.tsx': 1,
  'raw-control-in-page:pages/exceptions/Exceptions.tsx': 27,
  'page-imports-page:pages/exceptions/Exceptions.tsx': 1,
  'raw-control-in-page:pages/Help.tsx': 3,
  'raw-control-in-page:pages/inventory/Inventory.tsx': 38,
  'page-imports-page:pages/inventory/Inventory.tsx': 1,
  'raw-control-in-page:pages/Login.tsx': 7,
  'raw-control-in-page:pages/MyAccess.tsx': 3,
  'raw-control-in-page:pages/profit/Chart.tsx': 1,
  'raw-control-in-page:pages/profit/Mix.tsx': 6,
  'raw-control-in-page:pages/profit/OrderItems.tsx': 8,
  'raw-control-in-page:pages/profit/Overview.tsx': 11,
  'page-imports-page:pages/profit/Overview.tsx': 1,
  'raw-control-in-page:pages/profit/PnL.tsx': 6,
  'raw-control-in-page:pages/profit/Regions.tsx': 9,
  'raw-control-in-page:pages/profit/Trends.tsx': 7,
  'raw-control-in-page:pages/reports/Reports.tsx': 32,
  'page-imports-page:pages/reports/Reports.tsx': 1,
  'fetch-outside-http:pages/reports/Reports.tsx': 1,
  'raw-control-in-page:pages/settings/AccountTabs.tsx': 19,
  'raw-control-in-page:pages/settings/Diagnostics.tsx': 5,
  'page-imports-page:pages/settings/Diagnostics.tsx': 1,
  'raw-control-in-page:pages/settings/ParallelRun.tsx': 31,
  'page-imports-page:pages/settings/ParallelRun.tsx': 2,
  'raw-control-in-page:pages/ShopifyReporting.tsx': 8,
  'raw-control-in-page:pages/Summary.tsx': 4,
  'raw-control-in-page:pages/Targets.tsx': 12,
  'raw-control-in-page:pages/Users.tsx': 15,
};

const srcDir = join(process.cwd(), 'src');
const sources = walk(srcDir)
  .map(f => relative(srcDir, f).replaceAll('\\', '/'))
  .filter(f => /\.tsx?$/.test(f) && !/\.(test|Tests)\.tsx?$/.test(f) && !f.startsWith('test/'));

function actual(): Record<string, number> {
  const found: Record<string, number> = {};
  for (const file of sources) {
    for (const [rule, n] of Object.entries(violationsIn(file, readFileSync(join(srcDir, file), 'utf8')))) {
      found[`${rule}:${file}`] = n;
    }
  }
  return found;
}

describe('web architecture guard', () => {
  it('scans the app source', () => {
    expect(sources.length).toBeGreaterThan(30);
  });

  it('has no violation beyond the shrinking allow-list', () => {
    const found = actual();
    const keys = [...new Set([...Object.keys(found), ...Object.keys(ALLOWED)])].sort();
    const drift = keys
      .filter(k => (found[k] ?? 0) !== (ALLOWED[k] ?? 0))
      .map(k => (found[k] ?? 0) > (ALLOWED[k] ?? 0)
        ? `NEW   ${k}: ${found[k]} (allowed ${ALLOWED[k] ?? 0}) - see web/docs/conventions.md`
        : `FIXED ${k}: now ${found[k] ?? 0} - lower the ALLOWED entry to ${found[k] ?? 0} (delete it at 0)`);
    expect(drift, `\n${drift.join('\n')}\n\nCurrent map:\n${JSON.stringify(found, null, 2)}`).toEqual([]);
  });

  it('keeps atomic and screen folders complete', () => {
    expect(folderProblems(srcDir)).toEqual([]);
  });

  it('detects each rule (self-check)', () => {
    expect(violationsIn('pages/b2b/Invoices.tsx',
      "import { pct } from '../profit/format';\nimport x from './Parts/Row';\nexport const A = () => <><button /><table></table></>;"))
      .toEqual({ 'raw-control-in-page': 2, 'page-imports-page': 1 });
    expect(violationsIn('components/atoms/Button/Button.Component.tsx',
      "import { Card } from '../../organisms/Card';\nimport { get } from '@/services/http';\nconst c = 'bg-[#fff]';"))
      .toEqual({ 'layer-direction': 2, 'arbitrary-colour': 1 });
    expect(violationsIn('components/atoms/Tag/Tag.Component.tsx',
      "const a = 'uppercase tracking-widest font-black animate-pulse mt-[13px] bg-linear-to-r';\nconst b = '🚀 New';\nconst ok = 'text-sm font-medium tabular-nums gap-2';"))
      .toEqual({ 'visual-slop': 7 });
    expect(violationsIn('App.tsx', "fetch('/x'); localStorage.getItem('k');"))
      .toEqual({ 'fetch-outside-http': 1, 'storage-outside-storage': 1 });
    expect(violationsIn('services/http/http.service.ts', "/* fetch( in a comment */ fetch('/x');")).toEqual({});
    expect(violationsIn('components/organisms/Table/Table.Component.tsx', "import { Button } from '../../atoms/Button';")).toEqual({});
  });
});
