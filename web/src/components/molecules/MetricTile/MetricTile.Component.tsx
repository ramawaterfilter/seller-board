/* Layer: molecules > MetricTile. Purpose: a period or account tile: tinted heading, then figure
   lines (MetricLine) and actions. Headings keep the period colours of the parity profile; the
   figures stay neutral except net profit. */
import { useId } from 'react';
import { cx } from '../../../utils/cx';
import type { MetricLineProps, MetricTileProps, MetricTileTone } from './MetricTile.Types';

const TONE: Record<MetricTileTone, string> = {
  today: 'bg-tile-today text-on-tile', yesterday: 'bg-tile-yesterday text-on-tile', mtd: 'bg-tile-mtd text-on-tile',
  forecast: 'border-b border-dashed border-on-tile bg-tile-forecast text-on-tile', lastmonth: 'bg-tile-lastmonth text-on-tile',
  neutral: 'bg-surface-alt text-text',
};

export function MetricTile({ title, meta, tone = 'neutral', label, collapsible = false, actions, children }: MetricTileProps) {
  const id = useId();
  const heading = <>
    <h3 id={id} className="m-0 text-md font-medium">{title}</h3>
    {meta && <span className="text-xs opacity-80">{meta}</span>}
  </>;
  const body = <>
    <div className="flex flex-col px-4 py-2">{children}</div>
    {actions && <div className="flex flex-wrap items-center gap-2 px-4 pb-4">{actions}</div>}
  </>;
  const head = cx('flex flex-col gap-1 px-4 py-4', TONE[tone]);
  return <section data-metric-tile="" aria-label={label} aria-labelledby={label ? undefined : id}
    className="flex min-w-0 flex-col overflow-hidden rounded-lg border border-line bg-surface">
    {collapsible
      ? <details open><summary className={cx(head, 'cursor-pointer')}>{heading}</summary>{body}</details>
      : <><div className={head}>{heading}</div>{body}</>}
  </section>;
}

export function MetricLine({ label, value, detail, extra, variant = 'lead', emphasis = false, describedBy }: MetricLineProps) {
  const figure = <strong aria-describedby={describedBy} className={cx('font-medium tabular-nums',
    variant === 'lead' ? 'text-xl' : 'text-sm', emphasis ? 'text-accent' : 'text-text')}>{value}</strong>;
  if (variant === 'row') return <div className="flex flex-col py-1.5">
    <div className="flex items-baseline justify-between gap-2"><span className="text-xs text-muted">{label}</span>{figure}</div>
    {extra}</div>;
  return <div className="flex flex-col gap-1 py-2">
    <span className="text-xs text-muted">{label}</span>{figure}
    {detail && <span className="text-xs text-muted">{detail}</span>}
    {extra}</div>;
}
