import type { ButtonHTMLAttributes, ReactNode } from 'react';

const VARIANTS: Record<string, string> = {
  primary: 'primary-button',
  secondary: 'secondary-button',
  text: 'text-button',
};

export function Button({ variant = 'primary', icon, children, className, ...rest }: {
  variant?: 'primary' | 'secondary' | 'text';
  icon?: ReactNode;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button className={[VARIANTS[variant], className].filter(Boolean).join(' ')} {...rest}>
    {children}{icon}</button>;
}
