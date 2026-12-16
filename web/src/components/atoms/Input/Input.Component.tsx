/* Layer: atoms > Input. Purpose: single-line text, number, date or file input. 16 px+ text on
   mobile (no iOS zoom), 44 px target, radius 8, accent focus ring, danger border when invalid. */
import { cx } from '../../../utils/cx';
import type { InputProps } from './Input.Types';

export const CONTROL = 'min-h-11 w-full rounded-md border border-line-strong bg-surface-alt px-3 py-2 text-lg text-text '
  + 'placeholder:text-muted transition-colors duration-150 ease-standard focus-visible:border-accent '
  + 'focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-accent disabled:cursor-not-allowed '
  + 'disabled:opacity-60 aria-[invalid=true]:border-danger sm:text-md';

const FILE = 'py-1 file:mr-3 file:min-h-9 file:cursor-pointer file:rounded-sm file:border file:border-line '
  + 'file:bg-surface file:px-3 file:text-sm file:font-medium file:text-text';

export function Input({ className, type = 'text', ...rest }: InputProps) {
  return <input type={type} className={cx(CONTROL, type === 'file' && FILE, className)} {...rest} />;
}
