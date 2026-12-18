import { useMemo, useState } from 'react';
import { EyeOff, Eye, Merge, Undo2 } from 'lucide-react';
import { Badge, Button, Checkbox, Input, MoneyText, Select, Text, type BadgeTone } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import type { ProductItem } from '../../../services/costs';
import { useApiGet } from '../../../hooks/useApiGet';
import { useRunner } from '../../../hooks/useRunner';
import { send } from '../../../services/http';
import type { ProductsProps } from './Products.Types';
import { MergePicker } from './Parts/MergePicker';

/* Products (SCR-020): COGS coverage per product so missing costs are visible before they
   turn profit figures incomplete (GV-018). Hide / Show hidden is a display filter (spec SCR-020,
   data dictionary product.hidden): hidden products leave this table and the data-quality checks,
   their orders and costs stay in every total. Test orders leave totals through order rules.
   Merge (owner decision 2026-12-17; CALC-087): a duplicate's sales count under its target with the
   target's cost from the merge's first open month; merged duplicates are hidden by default. */
const STATUS: Record<ProductItem['cogs_status'], [tone: BadgeTone, label: string]> = {
  present: ['success', 'COGS complete'], partial: ['warning', 'Some sales without COGS'],
  missing: ['danger', 'No current COGS'],
};

export function Products({ workspace, csrf, preview, readOnly, onSessionExpired, onOpenBatches }: ProductsProps) {
  const [search, setSearch] = useState('');
  const [coverage, setCoverage] = useState('any');
  const [showHidden, setShowHidden] = useState(false);
  const [showMerged, setShowMerged] = useState(false);
  const [merging, setMerging] = useState<ProductItem | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const products = useApiGet<{ items: ProductItem[]; as_of: string }>(
    preview || !workspace ? null : '/products', workspace, onSessionExpired);
  const { busy, error, run } = useRunner(onSessionExpired, () => { products.retry(); setSelected(new Set()); });
  const all = useMemo(() => products.data?.items ?? [], [products.data]);
  const hiddenCount = new Set(all.filter(p => p.hidden).map(p => p.product_id)).size;
  const mergedCount = all.filter(p => p.merged_into).length;
  const rows = useMemo(() => all.filter(p => {
    const needle = search.trim().toLowerCase();
    const text = `${p.title} ${p.sku} ${p.tags.join(' ')}`.toLowerCase();
    return (showHidden || !p.hidden) && (showMerged || !p.merged_into) && (!needle || text.includes(needle))
      && (coverage === 'any' || p.cogs_status === coverage);
  }), [all, search, coverage, showHidden, showMerged]);
  // Hiding is per product (all its variants); one PATCH per selected product, with its revision.
  const chosen = [...new Map(all.filter(p => selected.has(p.product_id)).map(p => [p.product_id, p])).values()];
  const setHidden = (hidden: boolean) => void run(async () => {
    for (const p of chosen.filter(c => c.hidden !== hidden)) {
      await send('PATCH', `/products/${p.product_id}`, workspace, csrf, { revision: p.product_revision, hidden });
    }
  });
  const merge = (target: ProductItem) => void run(async () => {
    await send('POST', `/products/variants/${merging!.variant_id}/merge`, workspace, csrf, { to_variant_id: target.variant_id });
    setMerging(null);
  });
  const unmerge = (p: ProductItem) => void run(() =>
    send('DELETE', `/products/variants/${p.variant_id}/merge?revision=${p.merged_into!.revision}`, workspace, csrf));
  const toggle = (id: string) => setSelected(prev => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  if (preview) return <Panel title="Product master"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load products and their cost coverage" /></Panel>;

  const columns: DataColumn<ProductItem>[] = [
    ...(readOnly ? [] : [{ key: 'select', header: <span className="sr-only">Select</span>, cell: (p: ProductItem) =>
      <Checkbox label={<span className="sr-only">Select {p.title}</span>} checked={selected.has(p.product_id)}
        onChange={() => toggle(p.product_id)} /> }]),
    { key: 'product', header: 'Product / SKU', rowHeader: true,
      cell: p => <><Text block>{p.title}</Text><Text block tone="muted" size="xs" mono>{p.sku}</Text></> },
    { key: 'tags', header: 'Tags', cell: p => p.tags.join(', ') || '—' },
    { key: 'cogs', header: 'Current unit COGS', align: 'right', cell: p => <>
      <MoneyText value={p.current_unit_cost} />
      {p.current_since && <Text block tone="muted" size="xs">since {p.current_since}</Text>}</> },
    { key: 'batches', header: 'Batches', align: 'right', cell: p => p.batches },
    { key: 'sold', header: 'Units sold', align: 'right', cell: p => p.units_sold },
    { key: 'missing', header: 'Units without COGS', align: 'right', cell: p => p.units_without_cogs },
    { key: 'coverage', header: 'Coverage', cell: p => {
      const [tone, label] = STATUS[p.cogs_status];
      return <span className="flex flex-wrap gap-1"><Badge tone={tone} label={label} />
        {p.hidden && <Badge tone="neutral" label="Hidden" />}
        {p.merged_into && <Badge tone="neutral" label={`Merged into ${p.merged_into.sku}`} />}</span>;
    } },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: p => <span className="flex flex-wrap gap-2">
      <Button variant="secondary" onClick={() => onOpenBatches(p.variant_id)}>
        Cost batches<span className="sr-only"> for {p.title}</span></Button>
      {!readOnly && p.merged_into && <Button variant="ghost" disabled={busy} icon={<Undo2 size={16} aria-hidden="true" />}
        onClick={() => unmerge(p)}>Undo merge<span className="sr-only"> of {p.title}</span></Button>}
      {!readOnly && !p.merged_into && p.merged_from === 0 && <Button variant="ghost" disabled={busy}
        icon={<Merge size={16} aria-hidden="true" />} onClick={() => setMerging(p)}>
        Merge into…<span className="sr-only"> ({p.title})</span></Button>}</span> },
  ];

  return <Panel title="Product master" flush
    actions={<>
      <Field label="Search">{control =>
        <Input {...control} placeholder="Products, SKUs or tags" value={search} onChange={e => setSearch(e.target.value)} />}</Field>
      <Field label="COGS availability">{control =>
        <Select {...control} value={coverage} onChange={e => setCoverage(e.target.value)}>
          <option value="any">Any</option><option value="missing">No current COGS</option>
          <option value="partial">Some sales without COGS</option><option value="present">Complete</option></Select>}</Field>
      <Checkbox label={`Show hidden products${hiddenCount ? ` (${hiddenCount})` : ''}`} checked={showHidden}
        onChange={e => setShowHidden(e.target.checked)} />
      <Checkbox label={`Show merged products${mergedCount ? ` (${mergedCount})` : ''}`} checked={showMerged}
        onChange={e => setShowMerged(e.target.checked)} />
      {!readOnly && chosen.length > 0 && <span className="flex flex-wrap gap-2">
        <Button variant="secondary" loading={busy} icon={<EyeOff size={16} aria-hidden="true" />} onClick={() => setHidden(true)}>
          Hide selected ({chosen.length})</Button>
        {chosen.some(c => c.hidden) && <Button variant="ghost" disabled={busy} icon={<Eye size={16} aria-hidden="true" />}
          onClick={() => setHidden(false)}>Show selected</Button>}</span>}
    </>}
    footer={<div className="flex flex-wrap justify-between gap-2">
      <span>{rows.length} products{hiddenCount && !showHidden ? ` · ${hiddenCount} hidden` : ''}</span>
      <span>As of {products.data?.as_of ?? '—'}</span>
      <span className="basis-full">Hidden products still count in every total; use Order rules to leave test orders out.
        Sales of a merged product count under its target and use the target's cost; closed months are not changed.</span></div>}>
    {(products.error || error) && <div className="px-4 pb-4"><ErrorState message={products.error || error} retry={products.retry} /></div>}
    <DataTable caption="Products and COGS coverage" columns={columns} rows={rows} rowKey={p => p.variant_id}
      loading={products.loading && !products.data}
      empty={{ title: 'No products match', detail: 'Products appear once they are created or imported for this workspace' }} />
    {merging && <MergePicker source={merging} products={all} busy={busy} error={error} onPick={merge} onClose={() => setMerging(null)} />}
  </Panel>;
}
