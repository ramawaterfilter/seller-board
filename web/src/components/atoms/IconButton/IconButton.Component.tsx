/* Layer: atoms > IconButton. Purpose: icon-only action with a required accessible name. */
import { cx } from '../../../utils/cx';
import type { IconButtonProps } from './IconButton.Types';

export function IconButton({ label, icon, type = 'button', className, ...rest }: IconButtonProps) {
  return <button type={type} aria-label={label} title={label}
    className={cx('inline-flex size-11 items-center justify-center rounded-md text-muted transition-colors duration-150 '
      + 'ease-standard hover:bg-surface-alt hover:text-text focus-visible:outline-2 focus-visible:outline-accent '
      + 'disabled:cursor-not-allowed disabled:opacity-60', className)} {...rest}>{icon}</button>;
}
