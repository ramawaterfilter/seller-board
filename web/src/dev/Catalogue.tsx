import { useState, type ReactNode } from 'react';
import { Download, Trash2, Upload } from 'lucide-react';
import { Badge, Button, Checkbox, IconButton, Input, MoneyText, Select, Text, Textarea } from '../components/atoms';
import { ConfirmDelete, Field, Flags, Notice, Panel, ShareBar, StatCard, Tabs, ToggleGroup } from '../components/molecules';
import { DataTable } from '../components/organisms';
import { EmptyState, ErrorState } from '../components/templates';
import { Button as LegacyButton, Money, StaleBadge, StatusBadge, When } from '../components/ui';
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
  const [tab, setTab] = useState<'entity' | 'tax' | 'retention'>('entity');
  const [view, setView] = useState<'compat' | 'cm'>('compat');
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


    <Section title="Atoms">
      <div className="flex flex-wrap items-center gap-3">
        <Button>Apply costs</Button><Button variant="secondary" icon={<Download size={16} aria-hidden="true" />}>Export</Button>
        <Button variant="ghost">Cancel</Button><Button variant="danger" icon={<Trash2 size={16} aria-hidden="true" />}>Delete</Button>
        <Button loading>Saving</Button><Button disabled>Disabled</Button>
        <IconButton label="Upload file" icon={<Upload size={18} aria-hidden="true" />} />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {(['success', 'warning', 'danger', 'info', 'neutral'] as const).map(t => <Badge key={t} tone={t} label={t === 'warning' ? 'Stale' : t} />)}
      </div>
      <div className="flex flex-wrap items-center gap-4">
        <MoneyText value={{ amount: '148845.8800', currency: 'GBP' }} /><MoneyText value={{ amount: '1234567.8950', currency: 'INR' }} />
        <MoneyText value={null} />
      </div>
      <div className="flex flex-col gap-1">
        <Text>Gravity filter kit</Text><Text tone="muted" size="xs" mono>PKC2</Text>
        <Text tone="muted" size="xs">since 2026-10-01</Text><Text tone="danger" size="xs">Unit cost is required</Text>
      </div>
    </Section>

    <Section title="Molecules">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="SKU" hint="Product SKU or Shopify variant id">{p => <Input {...p} placeholder="PKC2" />}</Field>
        <Field label="Unit cost" error="Use up to 4 decimals">{p => <Input {...p} inputMode="decimal" defaultValue="12.34567" />}</Field>
        <Field label="Currency">{p => <Select {...p} defaultValue="GBP"><option>GBP</option><option>INR</option></Select>}</Field>
        <Field label="CSV file">{p => <Input {...p} type="file" />}</Field>
        <Field label="CSV content" className="sm:col-span-2">{p => <Textarea {...p} mono placeholder="sku,receipt_date,unit_cost,currency,comment" />}</Field>
        <Checkbox label="Include archived products" />
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="% refunds (units)" value="1.4%" detail="7 of 519 units" />
        <StatCard label="Sellable returns" value="28.6%" detail="2 restocked" />
        <StatCard label="Refunded · GBP" value={<MoneyText value={{ amount: '928.8500', currency: 'GBP' }} />} detail="COGS restored —" />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <ConfirmDelete name="Royal Mail profile" onConfirm={() => undefined} />
        <Flags flags={['COGS_MISSING', 'AD_SPEND_ESTIMATE']} />
      </div>
      <Tabs label="Account settings" idPrefix="cat" active={tab} onSelect={setTab}
        tabs={[{ id: 'entity', label: 'Entity & market' }, { id: 'tax', label: 'Tax' }, { id: 'retention', label: 'Retention' }]} />
      <ToggleGroup label="P&L view" value={view} onChange={setView} options={[['compat', 'Compat mode'], ['cm', 'Contribution']]} />
      <ShareBar segments={[{ key: 'shopify', percent: 62 }, { key: 'b2b', percent: 30 }, { key: 'other', percent: 8 }]} />
      <div role="tabpanel" id={`cat-panel-${tab}`} aria-labelledby={`cat-tab-${tab}`}><Text tone="muted">Panel for {tab}</Text></div>
      <div className="flex flex-col gap-2">
        <Notice>Read only: downloads work; saving needs costing write access</Notice>
        <Notice tone="warning">41 products sold without a cost batch</Notice>
        <Notice tone="success">32 rows valid, 0 problems</Notice>
      </div>
      <Panel title="Import product costs" description="Rows match a product by SKU or Shopify variant id"
        actions={<Button variant="secondary" icon={<Download size={16} aria-hidden="true" />}>Export current costs</Button>}
        footer="Validation writes nothing; the same file is never applied twice">
        <p className="m-0">Panel body</p>
      </Panel>
    </Section>

    <Section title="Organisms and templates">
      <Panel title="Products" flush>
        <DataTable caption="Products" rowKey={r => r.sku} columns={[
          { key: 'sku', header: 'Product / SKU', rowHeader: true, cell: (r: { sku: string; title: string; cost: string | null; units: number }) =>
            <span className="flex flex-col"><span>{r.title}</span><span className="font-code text-xs text-muted">{r.sku}</span></span> },
          { key: 'cost', header: 'Current unit COGS', align: 'right', cell: r => <MoneyText value={r.cost ? { amount: r.cost, currency: 'GBP' } : null} /> },
          { key: 'units', header: 'Units sold', align: 'right', cell: r => r.units },
          { key: 'state', header: 'COGS', cell: r => <Badge tone={r.cost ? 'success' : 'warning'} label={r.cost ? 'Costed' : 'Missing'} /> },
        ]} rows={[
          { sku: 'PKC2', title: 'Gravity filter kit', cost: '41.2000', units: 458 },
          { sku: 'P12C2D0', title: '12 L filter, 2 candles', cost: null, units: 102 },
        ]} />
      </Panel>
      <DataTable caption="Empty table" rowKey={() => 'x'} columns={[{ key: 'a', header: 'Feed', cell: () => null }]} rows={[]}
        empty={{ title: 'No feeds', detail: 'Point to a published CSV' }} />
      <EmptyState title="No records match" detail="Empty state: what is missing and the next action" action={<Button variant="secondary">Add feed</Button>} />
      <ErrorState message="Could not load costs" retry={() => undefined} />
    </Section>

    <Section title="Legacy components (components/ui, before the layer migration)">
      <div className="flex flex-wrap items-center gap-3">
        <LegacyButton>Primary</LegacyButton><LegacyButton variant="secondary">Secondary</LegacyButton><LegacyButton variant="text">Text</LegacyButton>
        <LegacyButton disabled>Disabled</LegacyButton>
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
