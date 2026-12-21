/* Layer: organisms > Sidebar. Purpose: main navigation, grouped as in the mockup, each entry with
   its register module tag. Mobile: a horizontal scroller under the brand; sm: an icon rail;
   lg: the full 232 px sidebar. Group captions are the Eyebrow atom (capitals kept, owner decision 2026-12-17). */
import { LayoutGrid } from 'lucide-react';
import { cx } from '../../../utils/cx';
import { Brand } from '../../atoms/Brand';
import { Button } from '../../atoms/Button';
import { Eyebrow } from '../../atoms/Eyebrow';
import { moduleTag, NAV_GROUPS, SHOW_REGISTER_IDS, tabsFor } from '../../../config/nav';
import type { ScreenId } from '../../../routes';
import type { SidebarProps } from './Sidebar.Types';

const NAV_SCREENS = new Set(NAV_GROUPS.flatMap(g => g.items.map(i => i.screen)));
const initials = (name: string) => (name || 'RCI').split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase();

export function Sidebar({ screen, workspaceName, preview, go, onSearch }: SidebarProps) {
  const tabs = screen ? tabsFor(screen) : undefined;
  return <aside className="flex w-full flex-col gap-3 border-b border-line bg-sidebar px-4 pt-3 sm:sticky sm:top-0
    sm:h-screen sm:w-19 sm:shrink-0 sm:overflow-y-auto sm:border-r sm:border-b-0 sm:px-2 sm:py-5 lg:w-58 lg:px-3">
    <div className="sm:hidden lg:block lg:px-1"><Brand /></div>
    <div className="hidden items-center gap-3 rounded-md border border-line bg-surface p-3 lg:flex">
      <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-md bg-accent-soft text-xs
        font-medium text-accent">{initials(workspaceName)}</span>
      <span className="flex min-w-0 flex-col">
        <strong className="text-sm font-medium wrap-anywhere text-text">{preview ? 'Interface preview' : workspaceName}</strong>
        <small className="text-xs text-muted">Commerce workbench</small></span>
    </div>
    <nav aria-label="Main navigation" className="flex gap-1 overflow-x-auto pb-2 sm:flex-col sm:gap-0 sm:overflow-visible sm:pb-0">
      {NAV_GROUPS.map(group => <div key={group.label} className="contents sm:flex sm:flex-col sm:gap-1">
        <Eyebrow tone="muted" className="hidden px-3 pt-4 pb-1 lg:block">{group.label}</Eyebrow>
        {group.items.map(({ screen: id, label, icon: Icon }) => {
          // A tab screen without its own nav entry highlights its group's first screen.
          const active = screen === id || (tabs?.[0] === id && !NAV_SCREENS.has(screen as ScreenId));
          return <button key={id} type="button" aria-current={active ? 'page' : undefined} onClick={() => go(id)}
            aria-label={label} title={label}
            className={cx('flex min-h-11 shrink-0 cursor-pointer items-center gap-2 whitespace-nowrap rounded-md px-3 text-left '
              + 'text-sm transition-colors duration-150 ease-standard focus-visible:outline-2 focus-visible:outline-offset-2 '
              + 'focus-visible:outline-accent sm:w-full sm:justify-center lg:justify-start',
            active ? 'bg-nav-active text-on-nav-active' : 'text-muted hover:bg-surface-alt hover:text-text')}>
            <Icon size={16} aria-hidden="true" />
            <span className="min-w-0 flex-1 sm:hidden lg:inline">{label}</span>
            {SHOW_REGISTER_IDS && <span aria-hidden="true" className="hidden text-xs text-muted lg:inline">{moduleTag(id)}</span>}
          </button>;
        })}
      </div>)}
    </nav>
    <div className="mt-auto hidden flex-col gap-2 pt-5 lg:flex">
      <Button variant="secondary" icon={<LayoutGrid size={16} aria-hidden="true" />} onClick={onSearch}>All screens</Button>
      <p className="m-0 text-center text-xs text-muted">Shopify + B2B focus</p>
    </div>
  </aside>;
}
