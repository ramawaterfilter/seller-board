/* Layer: atoms > Eyebrow. Purpose: the small capitals label above an auth heading or over a
   sidebar group (owner decision 2026-12-17: kept as in the mockup). Capitals come from the text
   itself, not a CSS transform; 12 px, no letter-spacing. The one place this style lives. */
import { cx } from '../../../utils/cx';
import type { EyebrowProps } from './Eyebrow.Types';

const TONE = { accent: 'font-medium text-accent', muted: 'text-muted' } as const;

export function Eyebrow({ tone = 'accent', className, children }: EyebrowProps) {
  return <span className={cx('text-xs', TONE[tone], className)}>{children.toUpperCase()}</span>;
}
