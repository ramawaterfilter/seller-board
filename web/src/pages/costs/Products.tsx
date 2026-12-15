import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import { EmptyState, ErrorState } from '../../components/ui';
import { StatusBadge } from '../../components/ui/StatusBadge';
import type { ProductItem } from '../../costsApi';
import { useApiGet } from '../../profitApi';
import { MoneyText } from '../profit/format';

/* Products (SCR-020): COGS coverage per product so missing costs are visible before they
   turn profit figures incomplete (GV-018). */
const STATUS: Record<ProductItem['cogs_status'], [tone: 'success' | 'warning' | 'danger', label: string]> = {
  present: ['success', 'COGS complete'], partial: ['warning', 'Some sales without COGS'],
  missing: ['danger', 'No current COGS'],
};

export function Products({ workspace, preview, onSessionExpired, onOpenBatches }: {
  workspace: string; preview: boolean; onSessionExpired: () => void; onOpenBatches: (variantId: string) => void;
}) {
  const [search, setSearch] = useState('');
  const [coverage, setCoverage] = useState('any');
  const products = useApiGet<{ items: ProductItem[]; as_of: string }>(
    preview || !workspace ? null : '/products', workspace, onSessionExpired);
  const rows = useMemo(() => (products.data?.items ?? []).filter(p => {
    const needle = search.trim().toLowerCase();
    const text = `${p.title} ${p.sku} ${p.tags.join(' ')}`.toLowerCase();
    return (!needle || text.includes(needle)) && (coverage === 'any' || p.cogs_status === coverage);
  }), [products.data, search, coverage]);

  if (preview) return <section className="panel"><EmptyState title="Preview shows the layout only"
    detail="Sign in to a workspace to load products and their cost coverage." /></section>;
  return <section className="panel data-table" aria-label="Products">
    <div className="table-toolbar">
      <h2 className="panel-title">Product master</h2>
      <label className="search-field"><Search size={16} aria-hidden="true" /><span className="sr-only">Search products or tags</span>
        <input placeholder="Search products or tags" value={search} onChange={e => setSearch(e.target.value)} /></label>
      <label className="topbar-field"><span>COGS availability</span>
        <select value={coverage} onChange={e => setCoverage(e.target.value)}>
          <option value="any">Any</option><option value="missing">No current COGS</option>
          <option value="partial">Some sales without COGS</option><option value="present">Complete</option></select></label>
    </div>
    {products.error && <ErrorState message={products.error} retry={products.retry} />}
    <div className="table-scroll"><table>
      <caption className="sr-only">Products and COGS coverage</caption>
      <thead><tr><th scope="col">Product / SKU</th><th scope="col">Tags</th>
        <th scope="col" className="numeric">Current unit COGS</th><th scope="col" className="numeric">Batches</th>
        <th scope="col" className="numeric">Units sold</th><th scope="col" className="numeric">Units without COGS</th>
        <th scope="col">Coverage</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
      <tbody>{rows.map(p => {
        const [tone, label] = STATUS[p.cogs_status];
        return <tr key={p.variant_id}>
          <th scope="row"><span className="row-title">{p.title}</span><span className="tiny muted block">{p.sku}</span></th>
          <td className="tiny">{p.tags.join(', ') || '—'}</td>
          <td className="numeric"><MoneyText value={p.current_unit_cost} />
            {p.current_since && <span className="tiny muted block">since {p.current_since}</span>}</td>
          <td className="numeric">{p.batches}</td><td className="numeric">{p.units_sold}</td>
          <td className="numeric">{p.units_without_cogs}</td>
          <td><StatusBadge tone={tone} label={label} /></td>
          <td><button type="button" className="secondary-button" onClick={() => onOpenBatches(p.variant_id)}>
            Cost batches<span className="sr-only"> for {p.title}</span></button></td></tr>;
      })}
      {!products.loading && !rows.length && <tr><td colSpan={8}><EmptyState title="No products match"
        detail="Products appear once they are created or imported for this workspace." /></td></tr>}
      </tbody></table></div>
    <div className="table-footer"><span>{rows.length} products · COGS method: cost per period, effective from each
      batch start date</span><span>As of {products.data?.as_of ?? '—'}</span></div>
  </section>;
}
