/* Layer: molecules > StatCard. Purpose: a stat is a number: label, figure, one quiet detail line
   (visual-quality.md §7: no sparklines or icons added to fill it). Cards in a row share a height. */
import type { StatCardProps } from './StatCard.Types';

export function StatCard({ label, value, detail, actions }: StatCardProps) {
  return <div className="flex h-full min-w-0 flex-col gap-1 rounded-lg border border-line bg-surface p-4">
    {actions
      ? <div className="flex items-start justify-between gap-2"><span className="text-sm text-muted">{label}</span>
        <span className="-mr-2 -mt-2 flex shrink-0">{actions}</span></div>
      : <span className="text-sm text-muted">{label}</span>}
    <strong className="text-xl font-medium leading-tight tabular-nums text-text">{value}</strong>
    {detail && <span className="text-xs text-muted">{detail}</span>}
  </div>;
}
