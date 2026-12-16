/* Layer: molecules > MorePopover. Purpose: a secondary button that opens a small non-modal panel
   (the tile "More · P&L", column choices). Closes on outside press and Esc. */
import { useEffect, useRef, useState } from 'react';
import { MoreHorizontal } from 'lucide-react';
import { Button } from '../../atoms/Button';
import type { MorePopoverProps } from './MorePopover.Types';

export function MorePopover({ label = 'More', children }: MorePopoverProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);
  return <div className="relative inline-flex" ref={ref}>
    <Button variant="secondary" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen(v => !v)}
      icon={<MoreHorizontal size={16} aria-hidden="true" />}>{label}</Button>
    {open && <div role="dialog" aria-label={label} onMouseDown={event => event.stopPropagation()}
      className="absolute top-full right-0 z-30 mt-2 min-w-80 rounded-lg border border-line bg-surface p-4 text-text shadow-high">
      {children}</div>}
  </div>;
}
