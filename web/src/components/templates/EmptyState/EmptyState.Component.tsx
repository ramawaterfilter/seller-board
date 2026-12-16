/* Layer: templates > EmptyState. Purpose: what is missing and the next action. */
import { Layers3 } from 'lucide-react';
import type { EmptyStateProps } from './EmptyState.Types';

export function EmptyState({ title, detail, action }: EmptyStateProps) {
  return <div className="flex flex-col items-center gap-2 px-5 py-10 text-center">
    <span className="grid size-10 place-items-center rounded-lg bg-surface-alt text-muted" aria-hidden="true"><Layers3 size={18} /></span>
    <p className="m-0 text-md font-medium text-text">{title}</p>
    {detail && <p className="m-0 max-w-md text-sm text-muted">{detail}</p>}
    {action && <div className="mt-2">{action}</div>}
  </div>;
}
