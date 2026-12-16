import { useState, type ReactNode } from 'react';
import { Button, EmptyState, ErrorState, Money, StaleBadge, StatusBadge, When } from '../components/ui';
import { cx } from '../utils/cx';
import '../design/themes/rama.css'; // dev-only preview of the RAMA token swap (not shipped)

/* Dev-only component catalogue (/dev/components; WEB_ARCHITECTURE_PLAN.md §3.4). main.tsx loads
   it behind a static import.meta.env.DEV check, so the production build drops it. Every
   component appears here in each state; a new component adds its section in the same change.
   Class names are literal strings so Tailwind's scanner sees them. */

const THEMES = ['dark', 'light', 'rama'] as const;

const SWATCHES: [string, string][] = [
  ['bg', 'bg-bg'], ['surface', 'bg-surface'], ['surface-alt', 'bg-surface-alt'], ['sidebar', 'bg-sidebar'],
  ['text', 'bg-text'], ['muted', 'bg-muted'], ['line', 'bg-line'], ['line-strong', 'bg-line-strong'],
  ['accent', 'bg-accent'], ['accent-soft', 'bg-accent-soft'], ['button', 'bg-button'], ['on-accent', 'bg-on-accent'],
  ['success', 'bg-success'], ['success-soft', 'bg-success-soft'], ['warning', 'bg-warning'], ['warning-soft', 'bg-warning-soft'],
  ['danger', 'bg-danger'], ['danger-soft', 'bg-danger-soft'], ['info', 'bg-info'], ['info-soft', 'bg-info-soft'],
  ['chart-1', 'bg-chart-1'], ['chart-2', 'bg-chart-2'], ['chart-3', 'bg-chart-3'], ['chart-4', 'bg-chart-4'],
  ['chart-5', 'bg-chart-5'], ['tile-today', 'bg-tile-today'], ['tile-yesterday', 'bg-tile-yesterday'], ['tile-mtd', 'bg-tile-mtd'],
  ['tile-forecast', 'bg-tile-forecast'], ['tile-lastmonth', 'bg-tile-lastmonth'], ['nav-active', 'bg-nav-active'], ['table-head', 'bg-table-head'],
];
const TEXT_SIZES: [string, string][] = [['xs', 'text-xs'], ['sm', 'text-sm'], ['md', 'text-md'], ['lg', 'text-lg'], ['xl', 'text-xl']];
const SPACES: [string, string][] = [['1 · 4 px', 'w-1'], ['2 · 8 px', 'w-2'], ['3 · 12 px', 'w-3'], ['4 · 16 px', 'w-4'], ['6 · 24 px', 'w-6'], ['8 · 32 px', 'w-8']];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="flex flex-col gap-3 rounded-md border border-line bg-surface p-4" aria-label={title}>
    <h2 className="text-lg font-semibold text-text">{title}</h2>{children}</section>;
}

export function Catalogue() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme ?? 'dark');
  const pick = (next: string) => { document.documentElement.dataset.theme = next; setTheme(next); };
  return <main className="mx-auto flex max-w-6xl flex-col gap-4 bg-bg p-6 font-ui text-md text-text">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-xl font-semibold">Component catalogue <span className="text-sm text-muted">(dev only)</span></h1>
      <div className="flex gap-2" role="group" aria-label="Theme">
        {THEMES.map(t => <button key={t} type="button" aria-pressed={theme === t} onClick={() => pick(t)}
          className={cx('min-h-11 rounded-md border px-4 text-sm',
            theme === t ? 'border-accent bg-accent-soft text-text' : 'border-line bg-surface text-muted')}>{t}</button>)}
      </div>
    </header>

    <Section title="Colour tokens">
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
        {SWATCHES.map(([name, cls]) => <li key={name} className="flex flex-col gap-1">
          <span className={cx('h-10 rounded-md border border-line', cls)} aria-hidden="true" />
          <code className="font-code text-xs text-muted">{name}</code></li>)}
      </ul>
    </Section>

    <Section title="Type scale">
      {TEXT_SIZES.map(([name, cls]) => <p key={name} className={cls}>{name} · Net profit ₹12,34,567.89</p>)}
    </Section>

    <Section title="Spacing (multiples of --space-1)">
      {SPACES.map(([name, cls]) => <div key={name} className="flex items-center gap-3">
        <span className={cx('h-3 bg-accent', cls)} aria-hidden="true" /><span className="text-sm text-muted">{name}</span></div>)}
    </Section>

    <Section title="Legacy components (components/ui, before the layer migration)">
      <div className="flex flex-wrap items-center gap-3">
        <Button>Primary</Button><Button variant="secondary">Secondary</Button><Button variant="text">Text</Button>
        <Button disabled>Disabled</Button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {(['success', 'warning', 'danger', 'info', 'neutral'] as const).map(t => <StatusBadge key={t} tone={t} label={t} />)}
        <StaleBadge stale /><StaleBadge stale={false} />
      </div>
      <div className="flex flex-wrap items-center gap-4">
        <Money value="1234567.8900" currency="INR" /><Money value="-178541.3400" currency="GBP" />
        <Money value="0.0000" currency="USD" /><When value="2026-12-16T10:24:00+00:00" tz="Europe/London" />
      </div>
      <EmptyState title="No records match" detail="Empty state: what is missing and the next action." />
      <ErrorState message="Error state: a safe message with a retry." retry={() => undefined} />
    </Section>
  </main>;
}
