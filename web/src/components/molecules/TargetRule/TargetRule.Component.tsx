/* Layer: molecules > TargetRule. Purpose: "Target 95%" with a thin progress bar and the server's
   status (icon + text) under a figure; nothing when the metric has no target (SCR-131, CALC-107). */
import Decimal from 'decimal.js';
import { Badge, type BadgeTone } from '../../atoms/Badge';
import { percent } from '../../../utils/format';
import type { TargetRuleProps, TargetStatusProps } from './TargetRule.Types';

const STATUS: Record<NonNullable<TargetStatusProps['status']>, [BadgeTone, string]> = {
  on_track: ['success', 'On track'], at_risk: ['warning', 'At risk'], off_track: ['danger', 'Off track'],
};

export function TargetStatus({ status }: TargetStatusProps) {
  if (!status) return <span>—</span>;
  const [tone, label] = STATUS[status];
  return <Badge tone={tone} label={label} />;
}

export function TargetRule({ item, label }: TargetRuleProps) {
  if (!item?.target) return null;
  // Presentation only: bar width from the server ratio string, clamped to 0..100.
  const width = item.progress == null ? null
    : Decimal.max(0, Decimal.min(100, new Decimal(item.progress).times(100))).toDecimalPlaces(0).toNumber();
  return <div className="mt-1 grid grid-cols-[1fr_auto] items-center gap-x-2 gap-y-0.5 text-xs text-muted">
    <span>Target {percent(item.progress, 0)}</span>
    <span className="row-span-2 self-center"><TargetStatus status={item.status} /></span>
    {width != null && <progress max={100} value={width} aria-label={`${label} target progress`} className="h-1.5 w-full accent-accent" />}
  </div>;
}
