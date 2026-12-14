import { StatusBadge } from './StatusBadge';

export function StaleBadge({ stale, freshLabel = 'fresh' }: {
  stale: boolean; freshLabel?: string;
}) {
  if (stale) return <StatusBadge tone="warning" label="STALE" />;
  return <StatusBadge tone="success" label={freshLabel} />;
}
