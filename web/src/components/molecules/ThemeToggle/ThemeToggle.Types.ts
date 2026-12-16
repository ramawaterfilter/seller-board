export interface ThemeToggleProps {
  /** Current theme; the button offers the other one. */
  theme: string;
  toggle: () => void;
}
