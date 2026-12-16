/* Layer: atoms > IconButton. Purpose: icon-only action with a required accessible name. Forwards
   its ref so a caller can return focus to it (e.g. after a drawer closes). */
import { forwardRef } from 'react';
import { cx } from '../../../utils/cx';
import type { IconButtonProps } from './IconButton.Types';

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, icon, type = 'button', className, ...rest }, ref) {
  return <button ref={ref} type={type} aria-label={label} title={label}
    className={cx('inline-flex size-11 items-center justify-center rounded-md text-muted transition-colors duration-150 '
      + 'ease-standard hover:bg-surface-alt hover:text-text focus-visible:outline-2 focus-visible:outline-accent '
      + 'disabled:cursor-not-allowed disabled:opacity-60', className)} {...rest}>{icon}</button>;
});
