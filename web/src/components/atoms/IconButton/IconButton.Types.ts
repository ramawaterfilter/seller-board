import type { ButtonHTMLAttributes, ReactNode } from 'react';

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  /** Required accessible name; icon-only buttons are otherwise silent. */
  label: string;
  icon: ReactNode;
}
