/* Layer: molecules > Field. Purpose: label + control + hint + error, with ids and aria wired. */
import { useId } from 'react';
import { cx } from '../../../utils/cx';
import type { FieldProps } from './Field.Types';

export function Field({ label, hint, error, className, children }: FieldProps) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined;
  return <div className={cx('flex min-w-0 flex-col gap-1', className)}>
    <label htmlFor={id} className="text-sm font-medium text-text">{label}</label>
    {children({ id, 'aria-describedby': describedBy, ...(error ? { 'aria-invalid': true as const } : {}) })}
    {hint && <p id={hintId} className="text-xs text-muted">{hint}</p>}
    {error && <p id={errorId} className="text-xs text-danger">{error}</p>}
  </div>;
}
