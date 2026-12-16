/* Layer: atoms > Checkbox. Purpose: a boolean with its label; the whole row is the 44 px target. */
import { cx } from '../../../utils/cx';
import type { CheckboxProps } from './Checkbox.Types';

export function Checkbox({ label, className, ...rest }: CheckboxProps) {
  return <label className={cx('inline-flex min-h-11 cursor-pointer items-center gap-2 text-md text-text', className)}>
    <input type="checkbox" className="size-4 cursor-pointer accent-accent" {...rest} />{label}</label>;
}
