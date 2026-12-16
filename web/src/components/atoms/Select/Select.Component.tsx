/* Layer: atoms > Select. Purpose: one value from a list (native select, same control style). */
import { cx } from '../../../utils/cx';
import { CONTROL } from '../Input';
import type { SelectProps } from './Select.Types';

export function Select({ className, children, ...rest }: SelectProps) {
  return <select className={cx(CONTROL, 'cursor-pointer pr-8', className)} {...rest}>{children}</select>;
}
