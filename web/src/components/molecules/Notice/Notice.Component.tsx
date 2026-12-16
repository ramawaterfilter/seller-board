/* Layer: molecules > Notice. Purpose: an inline message with icon + text (never colour alone).
   Danger is announced as an alert, the others as status. */
import { CircleCheck, CircleX, Info, TriangleAlert, type LucideIcon } from 'lucide-react';
import { cx } from '../../../utils/cx';
import type { NoticeProps, NoticeTone } from './Notice.Types';

const TONE: Record<NoticeTone, { cls: string; Icon: LucideIcon }> = {
  info: { cls: 'border-info/40 bg-info-soft text-text', Icon: Info },
  warning: { cls: 'border-warning/40 bg-warning-soft text-text', Icon: TriangleAlert },
  danger: { cls: 'border-danger/40 bg-danger-soft text-text', Icon: CircleX },
  success: { cls: 'border-success/40 bg-success-soft text-text', Icon: CircleCheck },
};
const ICON: Record<NoticeTone, string> = { info: 'text-info', warning: 'text-warning', danger: 'text-danger', success: 'text-success' };

export function Notice({ tone = 'info', children, action, className }: NoticeProps) {
  const { cls, Icon } = TONE[tone];
  return <div role={tone === 'danger' ? 'alert' : 'status'}
    className={cx('flex items-start gap-2 rounded-md border px-3 py-2 text-sm', cls, className)}>
    <Icon size={16} className={cx('mt-0.5 shrink-0', ICON[tone])} aria-hidden="true" />
    <div className="min-w-0 flex-1">{children}</div>{action}</div>;
}
