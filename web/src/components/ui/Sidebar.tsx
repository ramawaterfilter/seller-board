import type { ReactNode } from 'react';

export interface NavItem { label: string; path: string; active?: boolean; badge?: ReactNode }
export interface NavGroup { label: string; items: NavItem[] }

export function Sidebar({ groups, onNavigate }: {
  groups: NavGroup[]; onNavigate?: (path: string) => void;
}) {
  return <nav className="sidebar" aria-label="Sections">
    {groups.map(group => <div key={group.label}>
      <p className="nav-caption">{group.label}</p>
      {group.items.map(item => <button key={item.path} type="button"
        className={`nav-item${item.active ? ' active' : ''}`}
        aria-current={item.active ? 'page' : undefined}
        onClick={() => onNavigate?.(item.path)}>
        <span>{item.label}</span>{item.badge}</button>)}
    </div>)}
  </nav>;
}
