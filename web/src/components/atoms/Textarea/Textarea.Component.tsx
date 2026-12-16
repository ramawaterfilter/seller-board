/* Layer: atoms > Textarea. Purpose: multi-line text; `mono` for pasted data such as CSV. */
import { cx } from '../../../utils/cx';
import { CONTROL } from '../Input';
import type { TextareaProps } from './Textarea.Types';

export function Textarea({ mono = false, className, ...rest }: TextareaProps) {
  return <textarea className={cx(CONTROL, 'min-h-24 resize-y', mono && 'font-code text-sm sm:text-sm', className)} {...rest} />;
}
