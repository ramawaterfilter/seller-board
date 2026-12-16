/* Layer: molecules > ShareBar. Purpose: a decorative stacked share bar (channel mix, relative size).
   Hidden from assistive tech: the screen always prints the figures next to it. */
import type { ShareBarProps } from './ShareBar.Types';

const COLOR = ['bg-chart-1', 'bg-chart-2', 'bg-chart-3', 'bg-chart-4', 'bg-chart-5'];

export function ShareBar({ segments }: ShareBarProps) {
  return <span aria-hidden="true" className="flex h-2.5 w-full min-w-24 overflow-hidden rounded-sm bg-surface-alt">
    {segments.map((s, i) => <span key={s.key} data-segment={i} className={COLOR[(s.color ?? (i % 5) + 1) - 1]}
      style={{ width: `${s.percent}%` }} />)}
  </span>;
}
