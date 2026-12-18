/* Layer: atoms > Text. Purpose: the only way pages colour or size text (meta lines, codes, hints),
   so screens keep layout-only classes. Three text roles: default, muted, plus semantic tones. */
import { cx } from '../../../utils/cx';
import type { TextProps, TextSize, TextTone } from './Text.Types';

const TONE: Record<TextTone, string> = {
  default: 'text-text', muted: 'text-muted', accent: 'text-accent',
  success: 'text-success', warning: 'text-warning', danger: 'text-danger',
};
const SIZE: Record<TextSize, string> = { xs: 'text-xs', sm: 'text-sm', md: 'text-md', lg: 'text-lg' };

export function Text({ as: Tag = 'span', tone = 'default', size = 'sm', weight = 'normal', mono = false,
  tabular = false, block = false, breakAll = false, className, children }: TextProps) {
  return <Tag className={cx('m-0', TONE[tone], SIZE[size], weight === 'medium' ? 'font-medium' : 'font-normal',
    mono && 'font-code', tabular && 'tabular-nums', block && 'block', breakAll && 'break-all', className)}>{children}</Tag>;
}
