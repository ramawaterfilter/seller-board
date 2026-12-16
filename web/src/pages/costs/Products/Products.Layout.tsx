import { useMemo, useState } from 'react';
import { Badge, Button, Input, MoneyText, Select, Text, type BadgeTone } from '../../../components/atoms';
import { Field, Panel } from '../../../components/molecules';
import { DataTable, type DataColumn } from '../../../components/organisms';
import { EmptyState, ErrorState } from '../../../components/templates';
import type { ProductItem } from '../../../services/costs';
import { useApiGet } from '../../../hooks/useApiGet';
import type { ProductsProps } from './Products.Types';

/* Products (SCR-020): COGS coverage per product so missing costs are visible before they
   turn profit figures incomplete (GV-018). */
const STATUS: Record<ProductItem['cogs_status'], [tone: BadgeTone, label: string]> = {
  present: ['success', 'COGS complete'], partial: ['warning', 'Some sales without COGS'],
  missing: ['danger', 'No current COGS'],
};

export function Products({ workspace, preview, onSessionExpired, onOpenBatches }: ProductsProps) {
  const [search, setSearch] = useState('');
  const [coverage, setCoverage] = useState('any');
  const products = useApiGet<{ items: ProductItem[]; as_of: string }>(
    preview || !workspace ? null : '/products', workspace, onSessionExpired);
  const rows = useMemo(() => (products.data?.items ?? []).filter(p => {
    const needle = search.trim().toLowerCase();
    const text = `${p.title} ${p.sku} ${p.tags.join(' ')}`.toLowerCase();
    return (!needle || text.includes(needle)) && (coverage === 'any' || p.cogs_status === coverage);
  }), [products.data, search, coverage]);

  if (preview) return <Panel title="Product master"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load products and their cost coverage" /></Panel>;

  const columns: DataColumn<ProductItem>[] = [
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
      return <Badge tone={tone} label={label} />;
    } },
    { key: 'actions', header: <span className="sr-only">Actions</span>, cell: p =>
      <Button variant="secondary" onClick={() => onOpenBatches(p.variant_id)}>
        Cost batches<span className="sr-only"> for {p.title}</span></Button> },
  ];

  return <Panel title="Product master" flush
    actions={<>
      <Field label="Search">{control =>
        <Input {...control} placeholder="Products, SKUs or tags" value={search} onChange={e => setSearch(e.target.value)} />}</Field>
      <Field label="COGS availability">{control =>
        <Select {...control} value={coverage} onChange={e => setCoverage(e.target.value)}>
          <option value="any">Any</option><option value="missing">No current COGS</option>
          <option value="partial">Some sales without COGS</option><option value="present">Complete</option></Select>}</Field>
    </>}
    footer={<div className="flex flex-wrap justify-between gap-2">
      <span>{rows.length} products · COGS method: cost per period, effective from each batch start date</span>
      <span>As of {products.data?.as_of ?? '—'}</span></div>}>
    {products.error && <div className="px-4 pb-4"><ErrorState message={products.error} retry={products.retry} /></div>}
    <DataTable caption="Products and COGS coverage" columns={columns} rows={rows} rowKey={p => p.variant_id}
      loading={products.loading && !products.data}
      empty={{ title: 'No products match', detail: 'Products appear once they are created or imported for this workspace' }} />
  </Panel>;
}
