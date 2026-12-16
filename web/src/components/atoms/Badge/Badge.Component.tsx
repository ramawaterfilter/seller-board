/* Layer: atoms > Badge. Purpose: a status as icon + text + tone; colour never carries it alone
   (colour-blind rule). Quiet: radius 4, 12 px, weight 500, no pill, no glow. */
import { CircleCheck, CircleX, Info, MinusCircle, TriangleAlert, type LucideIcon } from 'lucide-react';
import { cx } from '../../../utils/cx';
import type { BadgeProps, BadgeTone } from './Badge.Types';

const TONE: Record<BadgeTone, { cls: string; Icon: LucideIcon }> = {
  success: { cls: 'border-success/40 bg-success-soft text-success', Icon: CircleCheck },
  warning: { cls: 'border-warning/40 bg-warning-soft text-warning', Icon: TriangleAlert },
  danger: { cls: 'border-danger/40 bg-danger-soft text-danger', Icon: CircleX },
  info: { cls: 'border-info/40 bg-info-soft text-info', Icon: Info },
  neutral: { cls: 'border-line bg-surface-alt text-muted', Icon: MinusCircle },
};

export function Badge({ tone, label, className }: BadgeProps) {
  const { cls, Icon } = TONE[tone];
  return <span data-tone={tone} className={cx('inline-flex items-center gap-1 whitespace-nowrap rounded-sm border px-2 '
    + 'py-0.5 text-xs font-medium', cls, className)}><Icon size={12} aria-hidden="true" />{label}</span>;
}
