/* Layer: molecules > Panel. Purpose: a titled card section. Radius 12, hairline border, quiet header
   (weight 500, sentence case, no tracking); padding 16 / 20 on wider screens. Header and footer are
   plain divs: <header>/<footer> inside a <form> would become page landmarks (duplicate banners). */
import { cx } from '../../../utils/cx';
import type { PanelProps } from './Panel.Types';

export function Panel({ title, description, actions, footer, flush = false, className, onSubmit, children }: PanelProps) {
  const Tag = onSubmit ? 'form' : 'section';
  return <Tag aria-label={title} onSubmit={onSubmit} className={cx('min-w-0 overflow-hidden rounded-lg border border-line bg-surface', className)}>
    <div className="flex flex-wrap items-start justify-between gap-3 px-4 pt-4 sm:px-5">
      <div className="flex min-w-0 flex-col gap-1">
        <h2 className="m-0 text-md font-medium leading-6 tracking-normal text-text">{title}</h2>
        {description && <p className="m-0 text-sm text-muted">{description}</p>}
      </div>
      {/* items-end: unlabelled buttons line up with the inputs of labelled fields beside them */}
      {actions && <div className="flex flex-wrap items-end gap-2">{actions}</div>}
    </div>
    <div className={cx(flush ? 'mt-4' : 'p-4 sm:p-5')}>{children}</div>
    {footer && <div className="border-t border-line px-4 py-3 text-xs text-muted sm:px-5">{footer}</div>}
  </Tag>;
}
