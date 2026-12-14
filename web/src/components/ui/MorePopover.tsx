import { useEffect, useRef, useState, type ReactNode } from 'react';
import { MoreHorizontal } from 'lucide-react';

export function MorePopover({ label = 'More', children }: {
  label?: string; children: ReactNode;
}) {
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
  return <div className="tile-more" ref={ref}>
    <button type="button" className="secondary-button" aria-expanded={open}
      aria-haspopup="dialog" onClick={() => setOpen(v => !v)}>
      <MoreHorizontal size={15} />{label}</button>
    {open && <div className="panel popover-panel" role="dialog" aria-label={label}
      onMouseDown={event => event.stopPropagation()}>{children}</div>}
  </div>;
}
