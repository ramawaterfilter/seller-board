/* Layer: organisms > Dialog. Purpose: a modal task on the native <dialog> (focus trap and return
   come from showModal); Esc closes through onClose, the title labels it. */
import { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';
import { IconButton } from '../../atoms/IconButton';
import type { DialogProps } from './Dialog.Types';

export function Dialog({ open, title, onClose, children, wide }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    // jsdom and older engines lack the modal API; fall back to the open
    // attribute so the dialog still renders and stays testable.
    if (open && !node.open) {
      if (typeof node.showModal === 'function') node.showModal();
      else node.setAttribute('open', '');
    }
    if (!open && node.open) {
      if (typeof node.close === 'function') node.close();
      else node.removeAttribute('open');
    }
  }, [open]);
  // Width cap matches the legacy dialog: 640 px, never wider than 92 % of the viewport.
  return <dialog ref={ref} aria-modal="true" aria-labelledby={titleId}
    className={(wide ? 'm-auto w-[min(64rem,96vw)] max-w-[96vw] ' : 'm-auto max-w-[min(40rem,92vw)] ') + 'rounded-xl border border-line bg-surface p-0 text-text shadow-high backdrop:bg-overlay'}
    onCancel={event => { event.preventDefault(); onClose(); }}
    onClose={onClose}>
    <div className="flex items-center justify-between gap-2 px-5 pt-4">
      <h2 id={titleId} className="m-0 text-lg font-medium">{title}</h2>
      <IconButton onClick={onClose} label={`Close ${title}`} icon={<X size={18} aria-hidden="true" />} />
    </div>
    {children}
  </dialog>;
}
