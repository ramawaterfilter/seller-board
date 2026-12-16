/* Layer: molecules > ToggleGroup. Purpose: one of a few views (Compat | Contribution, Sales | Net
   profit) as pressed buttons in a named group; the pressed one gets the quiet surface step. */
import { Button } from '../../atoms/Button';
import type { ToggleGroupProps } from './ToggleGroup.Types';

export function ToggleGroup<T extends string>({ label, value, options, onChange }: ToggleGroupProps<T>) {
  return <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1">
    {options.map(([v, text]) => <Button key={v} variant={v === value ? 'secondary' : 'ghost'} aria-pressed={v === value}
      onClick={() => onChange(v)}>{text}</Button>)}
  </div>;
}
