/* Layer: molecules > ConfirmDelete. Purpose: delete only after a second, explicit click; the
   second step can be cancelled. Accessible names: "Delete <name>", then "Confirm delete". */
import { useState } from 'react';
import { Button } from '../../atoms/Button';
import type { ConfirmDeleteProps } from './ConfirmDelete.Types';

export function ConfirmDelete({ name, onConfirm, busy = false, label = 'Delete' }: ConfirmDeleteProps) {
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return <Button variant="secondary" aria-label={`Delete ${name}`} disabled={busy}
      onClick={() => setConfirming(true)}>{label}</Button>;
  }
  return <span className="inline-flex flex-wrap gap-2">
    <Button variant="danger" loading={busy} onClick={onConfirm}>Confirm delete</Button>
    <Button variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>Cancel</Button>
  </span>;
}
