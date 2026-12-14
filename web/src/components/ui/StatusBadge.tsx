import {
  CircleCheck, CircleX, Info, MinusCircle, TriangleAlert, type LucideIcon,
} from 'lucide-react';

/* Colour-blind safe: every tone renders an icon AND a text label; colour alone
   never carries the status (StatusBadge.test.tsx). */
const TONES: Record<string, { cls: string; Icon: LucideIcon }> = {
  success: { cls: 'badge-success', Icon: CircleCheck },
  warning: { cls: 'badge-warning', Icon: TriangleAlert },
  danger: { cls: 'badge-danger', Icon: CircleX },
  info: { cls: 'badge-info', Icon: Info },
  neutral: { cls: 'badge-neutral', Icon: MinusCircle },
};

export function StatusBadge({ tone, label }: { tone: keyof typeof TONES; label: string }) {
  const { cls, Icon } = TONES[tone];
  return <span className={`outline-badge ${cls}`} data-tone={tone}>
    <Icon size={13} aria-hidden="true" />{label}</span>;
}
