import { Layers3, Moon, Sun } from 'lucide-react';

export * from './Button';
export * from './Dialog';
export * from './EmptyState';
export * from './ErrorState';
export * from './Input';
export * from './Money';
export * from './Select';
export * from './StatusBadge';
export * from './StaleBadge';
export * from './Table';
export * from './Tile';
export * from './When';

export function Brand() {
  return <div className="brand"><span className="brand-mark"><Layers3 size={23} /></span>
    <span>rama<span className="brand-sub">COMMERCE INTELLIGENCE</span></span></div>;
}

export function ThemeButton({ theme, toggle }: { theme: string; toggle: () => void }) {
  return <button className="icon-button" onClick={toggle}
    aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}>
    {theme === 'dark' ? <Sun size={19} /> : <Moon size={19} />}</button>;
}
