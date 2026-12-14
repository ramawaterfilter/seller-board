import { useEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';

export function Dialog({ open, title, onClose, children }: {
  open: boolean; title: string; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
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
  return <dialog ref={ref} className="ui-dialog" aria-label={title}
    onCancel={event => { event.preventDefault(); onClose(); }}
    onClose={onClose}>
    <div className="drawer-header">
      <h2>{title}</h2>
      <button className="icon-button" onClick={onClose} aria-label={`Close ${title}`}>
        <X size={18} /></button>
    </div>
    {children}
  </dialog>;
}
