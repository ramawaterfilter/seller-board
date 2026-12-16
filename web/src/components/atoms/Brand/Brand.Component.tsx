/* Layer: atoms > Brand. Purpose: the product wordmark with its Layers3 mark; lower case, the
   sub-label as small muted text (no uppercase tracking). */
import { Layers3 } from 'lucide-react';
import { cx } from '../../../utils/cx';
import type { BrandProps } from './Brand.Types';

export function Brand({ className }: BrandProps) {
  return <div className={cx('flex items-center gap-3 text-text', className)}>
    <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent" aria-hidden="true">
      <Layers3 size={20} /></span>
    <span className="flex flex-col text-xl font-semibold leading-tight">rama
      <span className="text-xs font-normal text-muted">commerce intelligence</span></span>
  </div>;
}
