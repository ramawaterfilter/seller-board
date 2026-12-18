import { useState } from 'react';
import { Button, Input, Text } from '../../../../../components/atoms';
import { Field } from '../../../../../components/molecules';
import { Dialog } from '../../../../../components/organisms';
import type { MergePickerProps } from './MergePicker.Types';

/* "Merge into…" (owner decision 2026-12-17; CALC-087 one COGS master): pick the real product a
   duplicate is the same item as. Targets are unmerged products other than the duplicate (no
   chains); search by SKU or title, first 20 matches. */
export function MergePicker({ source, products, busy, error, onPick, onClose }: MergePickerProps) {
  const [search, setSearch] = useState('');
  const needle = search.trim().toLowerCase();
  const targets = products.filter(p => !p.merged_into && p.variant_id !== source.variant_id
    && (!needle || `${p.sku} ${p.title}`.toLowerCase().includes(needle))).slice(0, 20);
  return <Dialog open title={`Merge ${source.title} into…`} onClose={onClose}>
    <div className="flex flex-col gap-3 px-5 pb-5 pt-2">
      <Text tone="muted" size="sm">Its sales will count under the product you pick and use that product's cost;
        closed months are not changed.</Text>
      {error && <div role="alert"><Text tone="danger" size="sm">{error}</Text></div>}
      <Field label="Search by SKU or title">{control =>
        <Input {...control} value={search} onChange={e => setSearch(e.target.value)} />}</Field>
      {targets.length === 0 ? <Text tone="muted">No product matches</Text>
        : <div className="flex flex-col gap-1">{targets.map(t =>
          <Button key={t.variant_id} variant="ghost" disabled={busy} className="justify-start py-2 text-left" onClick={() => onPick(t)}>
            <span className="min-w-0 whitespace-normal">{t.sku} · {t.title}</span></Button>)}</div>}
    </div>
  </Dialog>;
}
