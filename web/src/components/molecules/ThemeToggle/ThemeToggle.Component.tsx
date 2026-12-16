/* Layer: molecules > ThemeToggle. Purpose: switch between dark and light; names the target theme. */
import { Moon, Sun } from 'lucide-react';
import { IconButton } from '../../atoms/IconButton';
import type { ThemeToggleProps } from './ThemeToggle.Types';

export function ThemeToggle({ theme, toggle }: ThemeToggleProps) {
  return <IconButton onClick={toggle} label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
    icon={theme === 'dark' ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />} />;
}
