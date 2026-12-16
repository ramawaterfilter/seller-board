/* Layer: molecules > Tabs. Purpose: local section tabs (role tablist). Quiet underline: muted text,
   the active tab gets text colour and a 2 px accent underline; 44 px targets; scrolls on narrow screens. */
import { cx } from '../../../utils/cx';
import type { TabsProps } from './Tabs.Types';

export function Tabs<T extends string>({ label, tabs, active, onSelect, idPrefix }: TabsProps<T>) {
  return <div role="tablist" aria-label={label} className="flex gap-2 overflow-x-auto overflow-y-hidden border-b border-line">
    {tabs.map(t => <button key={t.id} type="button" role="tab" aria-selected={t.id === active}
      id={idPrefix && `${idPrefix}-tab-${t.id}`} aria-controls={idPrefix && t.id === active ? `${idPrefix}-panel-${t.id}` : undefined}
      onClick={() => onSelect(t.id)}
      className={cx('-mb-px min-h-11 cursor-pointer whitespace-nowrap border-b-2 px-3 text-sm transition-colors duration-150 '
        + 'ease-standard focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
      t.id === active ? 'border-accent text-text' : 'border-transparent text-muted hover:text-text')}>{t.label}</button>)}
  </div>;
}
