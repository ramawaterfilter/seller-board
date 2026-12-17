/* Layer: molecules > MorePopover. Purpose: a secondary button that opens a small non-modal panel
   (the tile "More · P&L", column choices). Closes on outside press, Esc, scroll and resize.
   The panel is portalled to <body> with fixed positioning under its button, so a card or panel
   with `overflow-hidden` (MetricTile, Panel) can never clip it. */
import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import { MoreHorizontal } from 'lucide-react';
import { Button } from '../../atoms/Button';
import type { MorePopoverProps } from './MorePopover.Types';

const GAP = 8;  // px between the button and the panel, and the minimum distance to the viewport edge

export function MorePopover({ label = 'More', children }: MorePopoverProps) {
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState<CSSProperties>({});
  const ref = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!ref.current?.contains(target) && !panel.current?.contains(target)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    const dismiss = () => setOpen(false);  // a fixed panel would drift from its button
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', escape);
    window.addEventListener('resize', dismiss);
    window.addEventListener('scroll', dismiss, true);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', escape);
      window.removeEventListener('resize', dismiss);
      window.removeEventListener('scroll', dismiss, true);
    };
  }, [open]);
  const toggle = () => {
    const box = ref.current?.getBoundingClientRect();
    if (box) setPlace({ top: box.bottom + GAP, right: Math.max(GAP, window.innerWidth - box.right) });
    setOpen(v => !v);
  };
  return <div className="relative inline-flex" ref={ref}>
    <Button variant="secondary" aria-expanded={open} aria-haspopup="dialog" onClick={toggle}
      icon={<MoreHorizontal size={16} aria-hidden="true" />}>{label}</Button>
    {open && createPortal(<div role="dialog" aria-label={label} ref={panel} style={place}
      className="fixed z-50 min-w-80 max-w-[calc(100vw-1rem)] rounded-lg border border-line bg-surface p-4 text-text shadow-high">
      {children}</div>, document.body)}
  </div>;
}
