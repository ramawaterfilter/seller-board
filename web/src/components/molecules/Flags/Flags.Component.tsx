/* Layer: molecules > Flags. Purpose: the data-quality flags on a figure as quiet badges
   (estimates are info, gaps are warnings); nothing when clean. */
import { FLAG_LABELS } from '../../../profitApi';
import { Badge } from '../../atoms/Badge';
import type { FlagsProps } from './Flags.Types';

export function Flags({ flags }: FlagsProps) {
  if (!flags.length) return null;
  return <span className="inline-flex flex-wrap gap-1">{flags.map(flag =>
    <Badge key={flag} tone={flag === 'AD_SPEND_ESTIMATE' || flag === 'ESTIMATE' ? 'info' : 'warning'}
      label={FLAG_LABELS[flag] ?? flag} />)}</span>;
}
