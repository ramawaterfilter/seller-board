/* Layer: atoms > Button. Purpose: one click action. Visual-quality rules: weight 500, radius 8,
   44 px touch target, colour step on hover (no scale), one easing curve, visible focus ring. */
import { LoaderCircle } from 'lucide-react';
import { cx } from '../../../utils/cx';
import type { ButtonProps, ButtonVariant } from './Button.Types';

const VARIANT: Record<ButtonVariant, string> = {
  primary: 'bg-button text-on-accent hover:opacity-90',
  secondary: 'border border-line-strong bg-surface text-text hover:bg-surface-alt',
  ghost: 'text-accent hover:bg-surface-alt',
  danger: 'border border-danger/40 bg-danger-soft text-danger hover:opacity-90',
};

export const BUTTON_BASE = 'inline-flex min-h-11 items-center justify-center gap-2 whitespace-nowrap rounded-md px-4 '
  + 'text-md font-medium transition-colors duration-150 ease-standard focus-visible:outline-2 '
  + 'focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-60';

export function Button({ variant = 'primary', icon, loading = false, fullWidth = false, type = 'button',
  disabled, className, children, ...rest }: ButtonProps) {
  return <button type={type} disabled={disabled || loading} aria-busy={loading || undefined}
    className={cx(BUTTON_BASE, VARIANT[variant], fullWidth && 'w-full', className)} {...rest}>
    {loading ? <LoaderCircle size={16} className="animate-spin" aria-hidden="true" /> : icon}
    {children}
  </button>;
}
